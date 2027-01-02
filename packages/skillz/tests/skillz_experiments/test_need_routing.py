"""`need --routing` on a fake harness: the size of the probe, the catalog, the two rates, and the report line."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

import pytest
from typing_extensions import override

from _need_skill import FakeNeed, entry, write_json, write_skill
from claude_need import need
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments.run import Stop, _need_report, _need_suite

MODEL = "claude-test-model"


def routed(name: str, prompt: str, kind: str) -> dict[str, object]:
    fields: dict[str, object] = {"name": name, "prompt": prompt, "kind": kind}
    return fields | {"expected_skill": None} if kind == "near-miss" else fields


ENTRIES = [entry("c1"), routed("t1", "START the report", "trigger"), routed("t2", "a report please", "trigger"),
           routed("n1", "START nothing", "near-miss")]


def write(root: Path, entries: Sequence[dict[str, object]] = ENTRIES, siblings: dict[str, str] | None = None) -> Path:
    """Write the skill. With `siblings`, place it in a `skills` directory beside one `SKILL.md` text per name."""
    if siblings is None:
        return write_skill(root, entries)
    parent = root / "skills"
    parent.mkdir()
    target = write_skill(parent, entries)
    for name, text in siblings.items():
        (parent / name).mkdir()
        _ = (parent / name / "SKILL.md").write_text(text)
    return target


def sibling(name: str, description: str = "Sorts files.") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\nSECRET BODY of {name}\n"


def stopped(target: Path, out: Path, **arguments: object) -> Stop:
    fake = FakeNeed()
    with pytest.raises(Stop) as stop:
        _ = need(target, out, MODEL, factory=fake.open, **arguments)  # pyright: ignore[reportArgumentType]
    assert fake.opened == 0
    return stop.value


def run(target: Path, out: Path, fake: FakeNeed, *, routing: bool = True, model: str = MODEL) -> dict[str, object]:
    question = stopped(target, out, routing=routing).data
    return need(target, out, model, live=True, factory=fake.open, routing=routing,
                approve_cases=cast(str, question["suite_hash"]),
                approve_budget=cast(dict[str, int], question["estimate"])["calls"])


def routing_of(result: dict[str, object]) -> dict[str, object]:
    return cast(dict[str, object], cast(dict[str, object], result["record"])["routing"])


@pytest.mark.ac("gh-933:AC-34")
def test_the_estimate_holds_three_calls_for_each_routing_prompt_and_the_budget_covers_the_sum(tmp_path: Path) -> None:
    target, out = write(tmp_path), tmp_path / "run"
    plain = cast(dict[str, object], stopped(target, out).data["estimate"])
    data = stopped(target, out, routing=True).data
    estimate = cast(dict[str, object], data["estimate"])

    assert "routing" not in plain
    plan = cast(dict[str, object], data["trial_plan"])
    assert set(cast(dict[str, object], plan["cases"])) == {"c1"}
    routing = cast(dict[str, object], plan["routing"])
    assert routing["repeats"] == 3 and len(cast(list[object], routing["prompts"])) == 3
    assert estimate["routing"] == {"calls": 9}
    assert estimate["calls"] == cast(int, plain["calls"]) + 9
    assert "3 routing prompts" in cast(str, data["question"])
    short = stopped(target, out, routing=True, approve_cases=data["suite_hash"],
                    approve_budget=cast(int, estimate["calls"]) - 1)
    assert short.code == "budget-unapproved"


@pytest.mark.ac("gh-933:AC-35")
def test_each_routing_prompt_runs_three_times_unchanged_with_the_siblings_as_stubs(tmp_path: Path) -> None:
    target = write(tmp_path, siblings={"sorter": sibling("sorter")})
    fake = FakeNeed()

    _ = run(target, tmp_path / "run", fake)

    sent = sorted(prompt for prompt, _, _ in fake.routed)
    assert sent == sorted(["START the report", "a report please", "START nothing"] * 3)
    assert all(skill == "skillz" and stubs == {"sorter": "Sorts files."} for _, skill, stubs in fake.routed)


@pytest.mark.ac("gh-933:AC-37")
def test_the_record_and_one_report_line_hold_the_two_rates_and_the_catalog(tmp_path: Path) -> None:
    result = run(write(tmp_path, siblings={"sorter": sibling("sorter")}), tmp_path / "run", FakeNeed())

    routing = routing_of(result)
    recall = cast(dict[str, object], routing["recall"])
    false_start = cast(dict[str, object], routing["false_start"])
    assert (routing["status"], routing["trials_per_prompt"], routing["catalog_size"]) == ("measured", 3, 2)
    assert (recall["starts"], recall["trials"], recall["rate"]) == (3, 6, 0.5)
    assert (false_start["starts"], false_start["trials"], false_start["rate"]) == (3, 3, 1.0)
    assert cast(float, recall["low"]) == pytest.approx(0.1876, abs=1e-4)
    assert cast(float, recall["high"]) == pytest.approx(0.8124, abs=1e-4)
    assert routing["catalog_hash"] and routing["skipped_siblings"] == []
    [line] = [line for line in cast(str, result["report"]).splitlines() if line.startswith("routing:")]
    assert line == ("routing: recall 0.50 (3 of 6, 0.19 to 0.81), false starts 1.00 (3 of 3, 0.44 to 1.00), "
                    + "catalog 2 skills")


@pytest.mark.ac("gh-933:AC-37")
def test_the_routing_line_does_not_change_the_families_or_the_answer(tmp_path: Path) -> None:
    target = write(tmp_path)

    with_probe = run(target, tmp_path / "one", FakeNeed())
    without = run(target, tmp_path / "two", FakeNeed(), routing=False)

    for key in ("families", "answer", "reason"):
        assert cast(dict[str, object], with_probe["record"])[key] == cast(dict[str, object], without["record"])[key]
    # The probe adds its own line, and its calls count in the run cost.
    lines, plain = ([line for line in cast(str, result["report"]).splitlines() if not line.startswith(("routing:", "run cost"))]
                    for result in (with_probe, without))
    assert lines == plain
    assert "routing" not in cast(dict[str, object], without["record"])


@pytest.mark.ac("gh-933:AC-37")
def test_a_class_with_no_prompt_has_no_rate(tmp_path: Path) -> None:
    result = run(write(tmp_path, ENTRIES[:2]), tmp_path / "run", FakeNeed())

    assert routing_of(result)["false_start"] == {"starts": 0, "trials": 0, "rate": None, "low": None, "high": None}
    assert "false starts no prompts" in cast(str, result["report"])


@pytest.mark.ac("gh-933:AC-37")
@pytest.mark.parametrize("changed", [False, True])
def test_only_a_changed_catalog_blocks_the_routing_comparison(tmp_path: Path, changed: bool) -> None:
    target = write(tmp_path)
    first = run(target, tmp_path / "one", FakeNeed())
    old_date = "2000-01-01T00:00:00Z"
    earlier = cast(dict[str, object], first["record"]) | {"requested_model": "older-model", "date": old_date}
    routing = routing_of(first) | {"date": old_date}
    earlier["routing"] = routing | ({"catalog_hash": "another"} if changed else {})
    write_json(target / "evals/need.json", {"version": 1, "records": [earlier]})

    result = run(target, tmp_path / "two", FakeNeed())

    comparison = cast(dict[str, object], result["comparison"])
    assert comparison["comparable"] is True and comparison["differs"] == []
    assert comparison.get("routing_differs") == (["catalog"] if changed else None)
    report = cast(str, result["report"])
    assert f"older-model at {old_date}" in report
    assert ("routing line not comparable with older-model: catalog differs" in report) is changed


@pytest.mark.parametrize("starts,low,high", [(0, 0.0, 0.3903), (3, 0.1876, 0.8124), (6, 0.6097, 1.0)])
def test_the_wilson_interval(starts: int, low: float, high: float) -> None:
    assert _need_report.wilson(starts, 6) == pytest.approx((low, high), abs=1e-4)


@pytest.mark.ac("gh-933:AC-35")
def test_a_skill_outside_a_skills_directory_is_the_whole_catalog(tmp_path: Path) -> None:
    target = write(tmp_path)
    (tmp_path / "neighbour").mkdir()
    _ = (tmp_path / "neighbour/SKILL.md").write_text(sibling("neighbour"))

    routing = routing_of(run(target, tmp_path / "run", FakeNeed()))

    assert routing["catalog_size"] == 1


@pytest.mark.ac("gh-933:AC-35")
def test_a_bad_or_linked_sibling_is_skipped_and_listed(tmp_path: Path) -> None:
    target = write(tmp_path, siblings={"sorter": sibling("sorter"), "broken": "no frontmatter\n",
                                       "escape": sibling("../escape"), "copy": sibling("skillz")})
    outside = tmp_path / "outside"
    outside.mkdir()
    _ = (outside / "SKILL.md").write_text(sibling("outside"))
    (target.parent / "linked").symlink_to(outside)
    (target.parent / "leaf").mkdir()
    (target.parent / "leaf/SKILL.md").symlink_to(outside / "SKILL.md")
    (target.parent / "notes").mkdir()
    fake = FakeNeed()

    routing = routing_of(run(target, tmp_path / "run", fake))

    assert fake.routed[0][2] == {"sorter": "Sorts files."}
    assert routing["catalog_size"] == 2
    assert routing["skipped_siblings"] == ["broken", "copy", "escape", "leaf", "linked"]


@pytest.mark.ac("gh-933:AC-35")
def test_a_quoted_sibling_description_is_staged_as_yaml_reads_it(tmp_path: Path) -> None:
    target = write(tmp_path, siblings={
        "double": sibling("double", '"Use the \\u0072eport \\"now\\"."'),
        "single": sibling("single", "'It''s a sorter.'"),
        "odd": sibling("odd", '"A \\x41 escape that only YAML reads."')})
    fake = FakeNeed()

    routing = routing_of(run(target, tmp_path / "run", fake))

    assert fake.routed[0][2] == {"double": 'Use the report "now".', "single": "It's a sorter."}
    assert routing["skipped_siblings"] == ["odd"]


def test_the_catalog_hash_follows_a_sibling_description_and_the_suite_hash_does_not(tmp_path: Path) -> None:
    target = write(tmp_path, siblings={"sorter": sibling("sorter")})
    before = run(target, tmp_path / "one", FakeNeed())
    _ = (target.parent / "sorter/SKILL.md").write_text(sibling("sorter", "Sorts photos."))

    after = run(target, tmp_path / "two", FakeNeed())

    assert routing_of(before)["catalog_hash"] != routing_of(after)["catalog_hash"]
    assert (cast(dict[str, object], before["record"])["suite_hash"]
            == cast(dict[str, object], after["record"])["suite_hash"])
    with pytest.raises(CodedError, match="catalog"):
        _ = run(target, tmp_path / "one", FakeNeed())


def test_the_suite_hash_covers_the_routing_prompts_only_with_routing(tmp_path: Path) -> None:
    target = write(tmp_path)
    plain, probed = _need_suite.load(target).identity, _need_suite.load(target, routing=True).identity
    changed = [*ENTRIES[:2], routed("t2", "another request", "trigger"), ENTRIES[3]]
    write_json(target / "evals/evals.json", {"skill_name": "skillz", "evals": changed})

    assert _need_suite.load(target).identity == plain
    assert _need_suite.load(target, routing=True).identity != probed


def test_the_suite_hash_follows_the_routing_selection_with_no_routing_prompt(tmp_path: Path) -> None:
    target = write(tmp_path, [entry("c1")])

    assert _need_suite.load(target, routing=True).identity != _need_suite.load(target).identity


@pytest.mark.ac("gh-933:AC-38")
def test_a_skill_that_disables_model_invocation_is_not_applicable_and_gets_no_call(tmp_path: Path) -> None:
    target = write(tmp_path)
    _ = (target / "SKILL.md").write_text(
        "---\nname: skillz\ndescription: probe\ndisable-model-invocation: true\n---\nWrite reports.\n")
    estimate = cast(dict[str, object], stopped(target, tmp_path / "run", routing=True).data["estimate"])
    fake = FakeNeed()

    result = run(target, tmp_path / "run", fake)

    assert estimate["routing"] == {"calls": 0} and fake.routed == []
    assert routing_of(result) == {"status": "not-applicable",
                                  "reason": "the skill declares disable-model-invocation: true",
                                  "date": cast(dict[str, object], result["record"])["date"]}
    assert "routing: not-applicable" in cast(str, result["report"])


@pytest.mark.ac("gh-933:AC-39")
def test_the_command_stops_on_an_adapter_with_no_routing_capability(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["need", "--target", str(write(tmp_path)), "--out", str(tmp_path / "run"), "--model", MODEL,
                 "--harness", "codex", "--routing"])

    report = cast(dict[str, object], json.loads(capsys.readouterr().err.splitlines()[-1]))
    assert code == 1 and report["code"] == "routing-unsupported"


class BrokenProbe(FakeNeed):
    """Run each arm trial, and raise in each routing probe."""

    def __init__(self, error: BaseException) -> None:
        super().__init__()
        self.error: BaseException = error

    @override
    def route(self, prompt: str, catalog: tuple[Candidate, Mapping[str, str]]) -> dict[str, object]:
        raise self.error


@pytest.mark.ac("gh-933:AC-37")
@pytest.mark.parametrize("error,reason", [
    (CodedError("isolation-failed", "the probe broke"), "isolation-failed"),
    (RuntimeError("the probe broke"), "RuntimeError"),
])
def test_a_failed_probe_keeps_the_answer_of_the_arms(tmp_path: Path, error: Exception, reason: str) -> None:
    target, fake = write(tmp_path), BrokenProbe(error)

    result = run(target, tmp_path / "one", fake)
    again = need(target, tmp_path / "one", MODEL, factory=FakeNeed().open, routing=True)
    without = run(target, tmp_path / "two", FakeNeed(), routing=False)

    assert result["phase"] == "complete" and again == result and fake.closed == 1
    for key in ("families", "answer", "reason"):
        assert cast(dict[str, object], result["record"])[key] == cast(dict[str, object], without["record"])[key]
    assert routing_of(result) == {"status": "failed", "reason": reason, "message": "the probe broke",
                                  "date": cast(dict[str, object], result["record"])["date"]}
    [line] = [line for line in cast(str, result["report"]).splitlines() if line.startswith("routing:")]
    assert line == f"routing: failed, {reason}: the probe broke"


@pytest.mark.ac("gh-933:AC-37")
def test_an_interrupt_in_the_probe_still_stops_the_run(tmp_path: Path) -> None:
    target, fake = write(tmp_path), BrokenProbe(KeyboardInterrupt())

    with pytest.raises(KeyboardInterrupt):
        _ = run(target, tmp_path / "run", fake)

    assert fake.closed == 1
    assert json.loads((tmp_path / "run/need.json").read_text())["phase"] == "failed"


@pytest.mark.ac("gh-933:AC-37")
@pytest.mark.parametrize("earlier", [
    {"status": "measured", "catalog_hash": "old"},
    {"status": "not-applicable", "reason": "disabled"},
    {"status": "failed", "reason": "RuntimeError", "message": "old"},
    None,
])
def test_a_kept_failed_probe_replaces_no_measured_routing(tmp_path: Path, earlier: dict[str, object] | None) -> None:
    target = write(tmp_path)
    first = run(target, tmp_path / "one", FakeNeed(), routing=False)
    record = cast(dict[str, object], first["record"]) | ({} if earlier is None else {"routing": earlier})
    write_json(target / "evals/need.json", {"version": 1, "records": [record]})

    result = run(target, tmp_path / "two", BrokenProbe(RuntimeError("new")))
    _ = need(target, tmp_path / "two", MODEL, factory=FakeNeed().open, routing=True, keep=True)

    [kept] = cast(list[dict[str, object]], json.loads((target / "evals/need.json").read_text())["records"])
    measured_before = earlier is not None and earlier["status"] != "failed"
    assert kept["routing"] == (earlier if measured_before else routing_of(result))


@pytest.mark.ac("gh-933:AC-37")
def test_a_failed_refresh_keeps_the_old_routing_date_and_prompt_identity(tmp_path: Path) -> None:
    target = write(tmp_path)
    old_date = "2000-01-01T00:00:00Z"
    first = run(target, tmp_path / "original", FakeNeed())
    original = cast(dict[str, object], first["record"])
    old_routing = routing_of(first)
    write_json(target / "evals/need.json", {"version": 1, "records": [
        original | {"date": old_date, "routing": old_routing | {"date": old_date}}]})
    changed = [*ENTRIES[:2], routed("t2", "START a different report", "trigger"), ENTRIES[3]]
    write_json(target / "evals/evals.json", {"skill_name": "skillz", "evals": changed})

    out = tmp_path / "refresh"
    refresh = run(target, out, BrokenProbe(RuntimeError("the refresh failed")))
    _ = need(target, out, MODEL, factory=FakeNeed().open, routing=True, keep=True)
    [kept] = _need_suite.earlier_records(target)
    current = run(target, tmp_path / "new-model", FakeNeed(), model="new-model")
    refreshed = cast(dict[str, object], refresh["record"])

    assert routing_of(refresh)["status"] == "failed"
    assert kept == refreshed | {"routing": old_routing | {"date": old_date}}
    assert kept["date"] != old_date and kept["suite_hash"] != original["suite_hash"]
    assert old_routing["date"] == original["date"]
    assert old_routing["catalog_hash"] == routing_of(current)["catalog_hash"]
    assert old_routing["prompt_hash"] != routing_of(current)["prompt_hash"]
    comparison = cast(dict[str, object], current["comparison"])
    assert comparison["comparable"] is True and comparison["differs"] == []
    assert comparison["routing_differs"] == ["prompt set"]
    report = cast(str, current["report"])
    assert f"{MODEL} at {old_date}" in report
    assert f"routing line not comparable with {MODEL}: prompt set differs" in report
