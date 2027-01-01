"""Check the input, approval and execution boundaries of an authored comparison."""
from __future__ import annotations

import sys
from functools import partial
from pathlib import Path
from typing import cast

import pytest
from _need_skill import CRITERION, entry, grading, write_grading, write_json, write_skill
from skillz_experiments._cases import CodedError, mapping
from skillz_experiments._intake import intake_contract
from skillz_experiments._records import read
from skillz_experiments.harness import Configuration
from skillz_experiments.run import Stop, review, run
from skillz_experiments.run._need_suite import input_hash

COMMAND = Path(__file__).parent / "e2e/fixtures/compare_cut.py"


def approve_cut_cases(target: Path) -> None:
    page = partial(review, target, intake_contract(target), target.parent / "review.html")
    _ = page(str(page()["case_hash"]))


def setup_cut(root: Path, *, grader: dict[str, object] | None = None) -> tuple[Path, Path, Configuration]:
    target = write_skill(root, [entry(name, f"Return the {name} value.", kind="task", family=name,
                                      assertions=["Preserve the data."], expected_output=expected)
                                for name, expected in (("upper", "ABC"), ("copy", "abc"), ("constant", "FIXED"))], name="skill")
    if grader:
        write_json(target / "evals/autoimprove.json", {"schema_version": 1, "status": "approved", "skill": "skill",
                   "invocation": "$skill run", "kinds": {"task": grader}, "editable": []})
    current = target / "SKILL.md"
    shorter = current.read_text() + "Optional line.\n"
    _ = current.write_text(shorter + "Uppercase.\n")
    cut = root / "cut.md"
    _ = cut.write_text(shorter)
    approve_cut_cases(target)
    return target, cut, Configuration.command(["/usr/bin/python3", str(COMMAND), str(root)], "offline")


def expect_stop(action: partial[dict[str, object]], expected: str) -> dict[str, object]:
    with pytest.raises(CodedError) as stopped:
        _ = action()
    assert stopped.value.code == expected, str(stopped.value)
    return stopped.value.data if isinstance(stopped.value, Stop) else {}


def test_another_cut_measures_the_last_accepted_skill_with_fresh_consent(tmp_path: Path) -> None:
    target, cut, config = setup_cut(tmp_path)
    write_json(target / "evals/need.json", {"records": ["not comparison evidence"]})
    call = partial(run, target, tmp_path / "one", "offline", adapter="command", configuration=config, compare_cut=cut)
    preview = expect_stop(call, "cases-unapproved")
    approved = partial(call, approve_cases=str(preview["case_hash"]))
    _ = expect_stop(partial(approved, approve_budget=25, live=True), "budget-unapproved")
    _ = expect_stop(partial(approved, approve_budget=24), "live-required")
    log = tmp_path / "vendor.jsonl"
    assert not log.exists()
    first = approved(approve_budget=24, live=True)
    assert first["phase"] == "complete" and first["calls"] == 24
    assert mapping(first["trial_plan"])["roles"] == config.identity()
    earlier = log.read_bytes()
    _ = expect_stop(partial(approved, approve_budget=24, live=True), "partial-run")

    # The author accepts and applies the first edit. The runner does neither.
    current = target / "SKILL.md"
    _ = current.write_text(cut.read_text())
    _ = cut.write_text(current.read_text().replace("Optional line.\n", ""))
    second = partial(run, target, tmp_path / "two", "offline", adapter="command", configuration=config, compare_cut=cut)
    next_plan = expect_stop(partial(second, approve_cases=str(first["case_hash"]), approve_budget=24, live=True), "cases-unapproved")
    assert log.read_bytes() == earlier
    assert next_plan["case_hash"] != first["case_hash"]
    before, after = mapping(first["trial_plan"]), mapping(next_plan["trial_plan"])
    assert after["skill_hash"] == before["cut_hash"]
    assert after["case_keys"] == before["case_keys"] and after["grading_hash"] == before["grading_hash"]
    assert mapping(next_plan["estimate"])["calls"] == 24


def test_no_spend_on_probe_failure_or_without_separate_trust(tmp_path: Path) -> None:
    probe = tmp_path / "tool.py"
    _ = probe.write_text("raise SystemExit(1)\n")
    target, cut, config = setup_cut(tmp_path, grader={"grader": "judge", "rubric": "Check the result.",
                                                  "task_probe": ["/usr/bin/python3", "-I", str(probe)]})
    out = tmp_path / "out"
    call = partial(run, target, out, "offline", adapter="command", configuration=config, compare_cut=cut)
    preview = expect_stop(call, "cases-unapproved")
    approved = partial(call, approve_cases=str(preview["case_hash"]), approve_budget=24, live=True)
    _ = expect_stop(approved, "review-changed")
    trusted = partial(approved, review=str(preview["reviewed_graders"]))
    _ = probe.write_text("raise SystemExit(0)\n")
    _ = expect_stop(trusted, "cases-unapproved")
    assert not (tmp_path / "vendor.jsonl").exists()
    _ = probe.write_text("raise SystemExit(1)\n")
    _ = expect_stop(trusted, "prerequisite-unavailable")
    record = read(out / "comparison.json")
    assert record["phase"] == "failed" and record["calls"] == 0 and record["trials"] == []
    assert record["error"] == "prerequisite-unavailable" and "pairs" not in record


@pytest.mark.parametrize("change", ["substitute", "unchanged", "frontmatter", "empty", "internal", "link", "two-cuts"])
def test_only_a_single_body_deletion(tmp_path: Path, change: str) -> None:
    target, cut, config = setup_cut(tmp_path)
    current = (target / "SKILL.md").read_text()
    if change == "internal":
        cut = target / "short.md"
        _ = cut.write_text(current.removesuffix("Uppercase.\n"))
    elif change == "link":
        link = tmp_path / "link"
        link.symlink_to(cut)
        cut = link
    else:
        text = {"substitute": cut.read_text().replace("Write", "Read"), "unchanged": current,
                "frontmatter": current.replace("description: probe\n", ""), "empty": current.split("Write")[0],
                "two-cuts": cut.read_text().replace("Write reports.\n", "")}[change]
        _ = cut.write_text(text)
    call = partial(run, target, tmp_path / "out", "offline", adapter="command", configuration=config, compare_cut=cut)
    _ = expect_stop(call, "comparison-cut")


def test_the_review_and_grading_are_two_separate_pins(tmp_path: Path) -> None:
    target, cut, config = setup_cut(tmp_path)
    call = partial(run, target, tmp_path / "out", "offline", adapter="command", configuration=config, compare_cut=cut)
    preview = expect_stop(call, "cases-unapproved")
    approved = partial(call, approve_budget=24, approve_cases=str(preview["case_hash"]), live=True)
    rows = grading(target)
    rows["copy"]["criteria"] = [CRITERION | {"must": True}]
    write_grading(target, rows)
    changed = expect_stop(approved, "cases-unapproved")
    assert mapping(changed["trial_plan"])["grading_hash"] != mapping(preview["trial_plan"])["grading_hash"]
    rows["copy"]["input_hash"] = "different"
    write_grading(target, rows)
    _ = expect_stop(approved, "grading-stale")
    write_grading(target, {})
    _ = expect_stop(approved, "case-criteria-missing")
    path = target / "evals/evals.json"
    document = read(path)
    entries = cast(list[dict[str, object]], document["evals"])
    entries[0]["assertions"] = ["Something different."]
    write_json(path, document)
    _ = expect_stop(approved, "review-changed")
    entries[0]["assertions"] = []
    write_json(path, document)
    _ = expect_stop(approved, "comparison-cases")
    assert not (tmp_path / "vendor.jsonl").exists()


def test_no_selection_draft_or_search(tmp_path: Path) -> None:
    target, cut, config = setup_cut(tmp_path)
    out = tmp_path / "out"
    call = partial(run, target, out, "offline", adapter="command", configuration=config, compare_cut=cut, live=True)
    for action in (partial(call, search=True), partial(call, seed=42), partial(call, case_ids=["copy"])):
        _ = expect_stop(action, "partial-run")
    write_json(out / "cases.draft.json", {"secret": "reserved"})
    _ = expect_stop(call, "partial-run")
    assert not (tmp_path / "vendor.jsonl").exists()


def test_do_not_drop_criteria_for_a_command_grader(tmp_path: Path) -> None:
    target, cut, config = setup_cut(tmp_path, grader={"grader": "command", "argv": ["/usr/bin/true"]})
    call = partial(run, target, tmp_path / "out", "offline", adapter="command", configuration=config, compare_cut=cut)
    _ = expect_stop(call, "comparison-cases")
    write_grading(target, {})
    plan = expect_stop(call, "cases-unapproved")
    assert mapping(plan["estimate"])["calls"] == 12 and plan["reviewed_graders"]


def test_never_silently_drop_safeguards_or_prerequisites(tmp_path: Path) -> None:
    target, cut, config = setup_cut(tmp_path, grader={"grader": "exact-json"})
    call = partial(run, target, tmp_path / "out", "offline", adapter="command", configuration=config, compare_cut=cut)
    _ = expect_stop(call, "comparison-cases")
    (target / "evals/autoimprove.json").unlink()
    approve_cut_cases(target)
    write_json(target / "evals/grading.json", {"version": 1, "cases": grading(target), "prerequisites": ["tool"]})
    _ = expect_stop(call, "grading-unreadable")


def test_old_grant_does_not_survive_replacing_output_or_changing_either_snapshot(tmp_path: Path) -> None:
    target, cut, config = setup_cut(tmp_path)
    out = tmp_path / "out"
    call = partial(run, target, out, "offline", adapter="command", configuration=config, compare_cut=cut)
    preview = expect_stop(call, "cases-unapproved")
    approved = partial(call, approve_budget=24, approve_cases=str(preview["case_hash"]), live=True)
    _ = out.rename(tmp_path / "old")
    current = expect_stop(approved, "cases-unapproved")
    _ = cut.write_text(cut.read_text().replace("Optional line.\n", ""))
    revised = expect_stop(approved, "cases-unapproved")
    _ = (target / "SKILL.md").write_text(cut.read_text() + "Another instruction.\n")
    different = expect_stop(approved, "cases-unapproved")
    assert len({plan["case_hash"] for plan in (preview, current, revised, different)}) == 4
    assert not (tmp_path / "vendor.jsonl").exists()


def test_replaced_runner_requires_fresh_consent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target, cut, _ = setup_cut(tmp_path)
    runner = tmp_path / "runner.pyz"
    _ = runner.write_bytes(b"version one")
    monkeypatch.setattr(sys, "argv", [str(runner)])
    cli = tmp_path / "codex"
    _ = cli.write_text("#!/bin/sh\nexit 97\n")
    cli.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    call = partial(run, target, tmp_path / "out", "offline", adapter="codex", judge_model="judge", compare_cut=cut)
    preview = expect_stop(call, "cases-unapproved")
    _ = runner.write_bytes(b"version two")
    changed = expect_stop(partial(call, approve_cases=str(preview["case_hash"]), approve_budget=24, live=True), "cases-unapproved")
    assert changed["archive_hash"] != preview["archive_hash"]
    assert changed["case_hash"] != preview["case_hash"]


def test_review_cannot_override_a_named_but_unstaged_fixture(tmp_path: Path) -> None:
    target, cut, config = setup_cut(tmp_path)
    path = target / "evals/evals.json"
    document = read(path)
    entries = cast(list[dict[str, object]], document["evals"])
    fixture = "evals/files/input.txt"
    (target / fixture).parent.mkdir()
    _ = (target / fixture).write_text("abc")
    prompt = f"Read {fixture} and return its value."
    entries[0]["prompt"] = prompt
    write_json(path, document)
    rows = grading(target)
    rows["upper"]["input_hash"] = input_hash(prompt, {})
    write_grading(target, rows)
    approve_cut_cases(target)
    call = partial(run, target, tmp_path / "out", "offline", adapter="command", configuration=config, compare_cut=cut)
    _ = expect_stop(call, "case-fixture-missing")
    assert not (tmp_path / "vendor.jsonl").exists()
