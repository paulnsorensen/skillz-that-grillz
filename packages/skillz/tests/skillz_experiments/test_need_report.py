"""The pure report of `need`: family rows, the answer, the cost, the comparison, and the text."""
from __future__ import annotations

from collections.abc import Sequence
from typing import cast

import pytest
from skillz_experiments.run import _need_report as report


def trial(arm: str, case: str, score: float | None, *, family: str = "default", status: str = "scored", repeat: int = 0,
          tokens: int | None = None, usd: float | None = None) -> dict[str, object]:
    return {"arm": arm, "case_id": case, "family": family, "repeat": repeat, "score": score, "status": status,
            "task_tokens": tokens, "cost_usd": usd, "model": None}


def trials(control: Sequence[float], skill: Sequence[float], family: str = "default") -> list[dict[str, object]]:
    """One case per position, two equal trials in each arm."""
    return [trial(arm, f"{family}-{index}", score, family=family, repeat=repeat)
            for arm, scores in (("control", control), ("skill", skill))
            for index, score in enumerate(scores) for repeat in range(report.TRIALS)]


def test_settings_hold_the_statistics_constants() -> None:
    assert report.SETTINGS == {"ceiling": 0.9, "min_cases": 3, "standard_errors": 2, "trials": 2, "control_retries": 1}


@pytest.mark.ac("gh-933:AC-16")
def test_family_row_holds_the_case_count_means_effect_and_interval() -> None:
    (row,) = report.family_rows(trials([0.5, 0.5, 0.5], [0.7, 0.8, 0.9]))

    assert (row["family"], row["cases"], row["finding"]) == ("default", 3, "skill-better")
    assert row["control_mean"] == pytest.approx(0.5)
    assert row["skill_mean"] == pytest.approx(0.8)
    assert row["effect"] == pytest.approx(0.3)
    half = 2 * 0.1 / 3**0.5
    assert row["interval"] == pytest.approx([0.3 - half, 0.3 + half])


@pytest.mark.ac("gh-933:AC-16")
def test_the_case_mean_averages_its_trials_and_rows_are_in_family_order() -> None:
    rows = report.family_rows([
        trial("control", "z", 0.2, family="zeta"), trial("control", "z", 0.4, family="zeta", repeat=1),
        trial("skill", "z", 1.0, family="zeta"), trial("skill", "z", 0.5, family="zeta", repeat=1),
        *trials([0.5], [0.5], "alpha"),
    ])

    assert [row["family"] for row in rows] == ["alpha", "zeta"]
    assert rows[1]["control_mean"] == pytest.approx(0.3)
    assert rows[1]["skill_mean"] == pytest.approx(0.75)
    assert rows[1]["interval"] is None


@pytest.mark.ac("gh-933:AC-16")
@pytest.mark.parametrize(("control", "skill", "finding"), [
    ([0.91, 0.91, 0.91], [1.0, 1.0, 1.0], "skill-better"),
    ([1.0, 1.0, 1.0], [0.91, 0.91, 0.91], "skill-worse"),
    ([0.5, 0.5, 0.5], [0.5, 0.6, 1.0], "no-difference-detected"),
    ([0.5, 0.6, 1.0], [0.5, 0.5, 0.2], "no-difference-detected"),
    ([0.7, 0.8, 0.9], [0.5, 0.5, 0.5], "skill-worse"),
    ([0.9, 0.9], [1.0, 1.0], "saturated"),
    ([1.0, 1.0, 1.0], [1.0, 1.0, 1.0], "saturated"),
    ([0.0, 0.0], [0.0, 0.0], "floor"),
    ([0.0, 0.0, 0.0], [0.0, 0.0, 0.0], "floor"),
    ([0.1, 0.1], [0.8, 0.8], "too-few-cases"),
    ([0.0, 0.0], [0.1, 0.1], "too-few-cases"),
    ([0.5, 0.5, 0.5], [0.5, 0.5, 0.5], "no-difference-detected"),
])
def test_the_first_matching_finding_wins(control: list[float], skill: list[float], finding: str) -> None:
    (row,) = report.family_rows(trials(control, skill))

    assert row["finding"] == finding


@pytest.mark.ac("gh-933:AC-16")
def test_float_noise_between_equal_case_means_is_not_an_effect() -> None:
    rows = [trial(arm, f"c{case}", score, repeat=repeat) for case in range(3)
            for arm, scores in (("control", (0.15, 0.15)), ("skill", (0.1, 0.2)))
            for repeat, score in enumerate(scores)]

    (row,) = report.family_rows(rows)

    assert row["finding"] == "no-difference-detected"


@pytest.mark.ac("gh-933:AC-8")
@pytest.mark.ac("gh-933:AC-16")
@pytest.mark.parametrize(("arm", "status"), [("control", "control-contaminated"), ("skill", "not-loaded")])
def test_a_failed_control_makes_the_family_unscored_over_a_clear_effect(arm: str, status: str) -> None:
    rows = [*trials([0.1, 0.1, 0.1], [0.9, 0.9, 0.9]), trial(arm, "default-0", None, status=status),
            *trials([0.5], [0.5], "other")]

    first, second = report.family_rows(rows)

    assert first == {"family": "default", "cases": 3, "control_mean": None, "skill_mean": None, "effect": None,
                     "interval": None, "finding": "unscored"}
    assert second["finding"] == "too-few-cases"


def rows_of(*pairs: tuple[str, float | None]) -> list[dict[str, object]]:
    return [{"family": f"f{index}", "finding": finding, "control_mean": control} for index, (finding, control) in enumerate(pairs)]


@pytest.mark.ac("gh-933:AC-17")
@pytest.mark.parametrize(("rows", "expected", "reason"), [
    (rows_of(), "unclear", "no family has a scored case"),
    (rows_of(("skill-better", 0.1), ("unscored", None)), "unclear", "a control failed in 1 of 2 families"),
    (rows_of(("skill-worse", 0.95), ("saturated", 0.95)), "harmful", "the skill is worse in 1 of 2 families and better in none"),
    (rows_of(("skill-worse", 0.95), ("skill-better", 0.95)), "mixed", "the skill is better in 1 and worse in 1 of 2 families"),
    (rows_of(("skill-better", 0.91), ("saturated", 0.9)), "not-needed", "the control is at or above 0.9 in 2 of 2 families"),
    (rows_of(("skill-better", 0.91), ("floor", 0.0)), "needed", "the skill is better in 1 of 2 families and worse in none"),
    (rows_of(("skill-better", 0.1)), "needed", "the skill is better in 1 of 1 family and worse in none"),
    (rows_of(("no-difference-detected", 0.5), ("saturated", 0.95)), "unclear",
     "the skill is neither better nor worse in 2 of 2 families"),
])
def test_the_first_matching_answer_rule_wins(rows: list[dict[str, object]], expected: str, reason: str) -> None:
    assert report.answer(rows) == (expected, reason)


@pytest.mark.parametrize(("presence", "absence", "reason"), [
    (1, 2, "a presence control failed in 1 of 1 family"),
    (2, 1, "an absence control failed in 1 of 1 family"),
    (1, 1, "a presence and an absence control failed in 1 of 1 family"),
], ids=["presence", "absence", "both"])
def test_the_answer_names_the_kind_of_control_that_failed(presence: int, absence: int, reason: str) -> None:
    controls = {"presence": {"passed": presence, "total": 2}, "absence": {"passed": absence, "total": 2}}

    assert report.answer(rows_of(("unscored", None)), controls) == ("unclear", reason)

SPENT = [
    trial("skill", "a", 1.0, tokens=100, usd=0.25), trial("skill", "a", None, status="not-loaded", tokens=200, usd=0.5),
    trial("control", "a", 1.0, tokens=200, usd=0.125),
    trial("control", "a", None, status="control-contaminated", tokens=50, usd=0.0625),
    trial("control", "b", 1.0, tokens=50, usd=0.0625),
]


def record(**changes: object) -> dict[str, object]:
    cost = report.cost(SPENT) | {"run": {"usd": 1.6, "calls": 22, "priced_calls": 22}}
    base: dict[str, object] = {
        "harness": "claude", "cli_version": "2.0", "engine_hash": "e1", "requested_model": "sonnet",
        "observed_model": "claude-new", "suite_hash": "s1", "skill_hash": "k1", "date": "2026-12-27T00:00:00Z",
        "kinds": ["task"], "case_ids": ["a", "b"],
        "families": report.family_rows(trials([0.4, 0.4, 0.4], [0.7, 0.7, 0.7])), "answer": "needed",
        "reason": "the skill is better in 1 of 1 family and worse in none", "skipped": [], "skill_only": [],
        "cost": cost, "controls": cost["controls"],
    }
    return base | changes


@pytest.mark.ac("gh-933:AC-18")
def test_cost_sums_each_arm_and_counts_the_controls_that_passed() -> None:
    assert report.cost(SPENT) == {
        "skill": {"task_tokens": 300, "usd": 0.75},
        "control": {"task_tokens": 300, "usd": 0.25},
        "spend_ratio": 1.0,
        "controls": {"presence": {"passed": 1, "total": 2}, "absence": {"passed": 2, "total": 3},
                     "grading": {"passed": 3, "total": 3}},  # A trial that failed its arm control has no grade.
    }


@pytest.mark.ac("gh-933:AC-18")
@pytest.mark.parametrize("control_tokens", [None, 0])
def test_the_spend_ratio_needs_both_sums_and_a_nonzero_control(control_tokens: int | None) -> None:
    spent = report.cost([trial("skill", "a", 1.0, tokens=10), trial("control", "a", 1.0, tokens=control_tokens)])

    assert spent["control"] == {"task_tokens": control_tokens, "usd": None}
    assert spent["spend_ratio"] is None


@pytest.mark.ac("gh-933:AC-18")
def test_an_arm_total_is_unknown_when_a_trial_of_the_arm_reports_no_value() -> None:
    spent = report.cost([
        trial("skill", "a", 1.0, tokens=100, usd=0.25), trial("skill", "a", 1.0, repeat=1, tokens=100, usd=0.25),
        trial("control", "a", 1.0, tokens=100, usd=0.25), trial("control", "a", 1.0, repeat=1),
    ])

    assert spent["skill"] == {"task_tokens": 200, "usd": 0.5}
    assert spent["control"] == {"task_tokens": None, "usd": None}
    assert spent["spend_ratio"] is None


@pytest.mark.ac("gh-933:AC-18")
def test_the_cost_line_holds_tokens_dollars_ratio_and_controls() -> None:
    text = report.render(record(), None)

    assert ("arm cost (task calls of the trials, without voided attempts): "
            "skill 300 task tokens ($0.7500), control 300 task tokens ($0.2500), spend ratio 1.00; "
            "controls passed: presence 1 of 2, absence 2 of 3, grading 3 of 3") in text.splitlines()


@pytest.mark.ac("gh-933:AC-18")
def test_the_cost_line_omits_dollars_that_the_adapter_does_not_report() -> None:
    cost = (report.cost([trial("skill", "a", 1.0), trial("control", "a", 1.0)])
            | {"run": {"usd": None, "calls": 2, "priced_calls": 0}})

    text = report.render(record(cost=cost, controls=cost["controls"]), None)

    assert ("arm cost (task calls of the trials, without voided attempts): "
            "skill unknown task tokens, control unknown task tokens, spend ratio unknown; "
            "controls passed: presence 1 of 1, absence 1 of 1, grading 2 of 2") in text.splitlines()


@pytest.mark.ac("gh-933:AC-16")
@pytest.mark.ac("gh-933:AC-17")
def test_the_report_starts_with_the_family_rows_and_the_answer_line() -> None:
    families = report.family_rows([*trials([0.4, 0.4, 0.4], [0.7, 0.7, 0.7]),
                                   trial("skill", "x", None, family="zeta", status="not-loaded")])

    lines = report.render(record(families=families, answer="unclear", reason="a control failed in 1 of 2 families"), None).splitlines()

    assert lines[:3] == [
        "default: 3 cases, control 0.40, skill 0.70, effect +0.30, skill-better",
        "zeta: 1 case, control -, skill -, effect -, unscored",
        "unclear on these cases: a control failed in 1 of 2 families",
    ]


@pytest.mark.ac("gh-933:AC-6")
def test_the_report_names_what_only_the_skill_arm_had_on_one_line() -> None:
    text = report.render(record(skill_only=["companion alpha", "agent beta"]), None)

    assert "the skill arm also had: companion alpha, agent beta; the control arm had none" in text.splitlines()
    assert "the skill arm also had" not in report.render(record(), None)


@pytest.mark.ac("gh-933:AC-12")
def test_the_report_lists_each_skipped_case_with_its_reason() -> None:
    skipped = [{"case_id": "c7", "reason": "not-applicable"}, {"case_id": "c8", "reason": "not-applicable"}]

    lines = report.render(record(skipped=skipped), None).splitlines()

    assert lines[-2:] == ["skipped c7: not-applicable", "skipped c8: not-applicable"]


def test_the_model_key_prefers_the_observed_model() -> None:
    assert report.model_key({"observed_model": "seen", "requested_model": "asked"}) == "seen"
    assert report.model_key({"observed_model": "", "requested_model": "asked"}) == "asked"
    assert report.model_key({"requested_model": "asked"}) == "asked"


def older(model: str, date: str, **changes: object) -> dict[str, object]:
    families = report.family_rows(trials([0.95, 0.95], [1.0, 1.0]))
    return record(observed_model=model, date=date, families=families) | changes


@pytest.mark.ac("gh-933:AC-20")
def test_compare_picks_the_newest_record_of_another_model_on_the_same_harness() -> None:
    earlier = [
        older("claude-old", "2026-05-01T00:00:00Z", case_ids=["b", "a"]),
        older("claude-older", "2026-01-01T00:00:00Z"),
        older("claude-new", "2026-11-01T00:00:00Z"),
        older("gpt", "2026-12-01T00:00:00Z", harness="codex"),
        older("claude-old", "2026-12-02T00:00:00Z", kinds=["journey"]),
        older("narrow", "2026-12-03T00:00:00Z", case_ids=["a"]),
        older("same-count", "2026-12-04T00:00:00Z", case_ids=["a", "c"]),
    ]

    comparison = report.compare(record(), earlier)

    assert comparison == {
        "against": {"model": "claude-old", "date": "2026-05-01T00:00:00Z"}, "comparable": True, "differs": [],
        "families": [{"family": "default", "earlier": "saturated", "current": "skill-better"}],
    }
    lines = report.render(record(), comparison).splitlines()
    assert lines[-2:] == ["model change from claude-old to claude-new", "  default: saturated -> skill-better"]


@pytest.mark.ac("gh-933:AC-20")
def test_compare_ignores_other_harnesses_and_the_same_model() -> None:
    earlier = [older("claude-new", "2026-05-01T00:00:00Z"), older("gpt", "2026-05-01T00:00:00Z", harness="codex")]

    assert report.compare(record(), earlier) is None
    assert "model change" not in report.render(record(), None)


@pytest.mark.ac("gh-933:AC-20")
def test_a_model_change_names_the_engine_and_cli_version_that_differ() -> None:
    requested = older("", "2026-05-01T00:00:00Z", requested_model="opus", engine_hash="e0", cli_version="1.0",
                      families=report.family_rows(trials([0.5], [0.5], "gone")))
    del requested["observed_model"]

    comparison = report.compare(record(), [requested])

    assert comparison is not None
    assert comparison["differs"] == ["engine", "cli-version"]
    assert cast(list[object], comparison["families"]) == [
        {"family": "default", "earlier": None, "current": "skill-better"},
        {"family": "gone", "earlier": "too-few-cases", "current": None},
    ]
    assert report.render(record(), comparison).splitlines()[-4:] == [
        "model change from opus to claude-new", "  default: none -> skill-better", "  gone: too-few-cases -> none",
        "also differs: engine, cli-version",
    ]


@pytest.mark.ac("gh-933:AC-21")
@pytest.mark.parametrize(("changes", "differs"), [
    ({"suite_hash": "s0"}, ["suite"]),
    ({"skill_hash": "k0"}, ["skill"]),
    ({"suite_hash": "s0", "skill_hash": "k0", "engine_hash": "e0", "cli_version": "1.0"},
     ["suite", "skill", "engine", "cli-version"]),
])
def test_another_suite_or_skill_is_not_comparable(changes: dict[str, object], differs: list[str]) -> None:
    comparison = report.compare(record(), [older("claude-old", "2026-05-01T00:00:00Z", **changes)])

    assert comparison is not None
    assert (comparison["comparable"], comparison["differs"], comparison["families"]) == (False, differs, [])
    assert report.render(record(), comparison).splitlines()[-1] == (
        f"not comparable as a model change with claude-old: {', '.join(differs)} differs")


@pytest.mark.ac("gh-933:AC-20")
@pytest.mark.parametrize(("earlier", "current", "listed"), [
    ("j1", "j2", True), ("j1", None, True), (None, "j2", True), (None, None, False), ("j1", "j1", False)])
def test_a_model_change_names_another_judge_model(earlier: str | None, current: str | None, listed: bool) -> None:
    old = older("claude-old", "2026-05-01T00:00:00Z", judge_model=earlier)

    comparison = report.compare(record(judge_model=current), [old])

    # The built-in judge follows the task model, so another judge is named and does not block the comparison.
    assert comparison is not None
    assert (comparison["comparable"], comparison["differs"]) == (True, ["judge"] if listed else [])
    assert ("also differs: judge" in report.render(record(judge_model=current), comparison).splitlines()) is listed


@pytest.mark.ac("gh-933:AC-20")
@pytest.mark.parametrize(("earlier", "current", "listed"), [
    ("low", "high", True), ("low", None, True), (None, "high", True), (None, None, False), ("low", "low", False)])
def test_a_model_change_names_another_effort(earlier: str | None, current: str | None, listed: bool) -> None:
    old = older("claude-old", "2026-05-01T00:00:00Z", effort=earlier)

    comparison = report.compare(record(effort=current), [old])

    assert comparison is not None
    assert (comparison["comparable"], comparison["differs"]) == (True, ["effort"] if listed else [])
    assert ("also differs: effort" in report.render(record(effort=current), comparison).splitlines()) is listed
