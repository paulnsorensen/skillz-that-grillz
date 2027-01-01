"""Run the same three approved tasks on two snapshots through the installed archive."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from functools import partial
from pathlib import Path
from typing import cast

from named_cases_support import stopped
from skillz_experiments._cases import mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
from skillz_experiments.run._need_suite import input_hash
from support import BUNDLE, CRITERIA, FIXTURES, PYTHON, call_cli, cli_error, make_scenario, make_vendor_bin, read_events, snapshot

bundle = partial(call_cli, cli=BUNDLE)


def test_one_cut_on_three_authored_tasks(tmp_path: Path) -> None:
    skill = make_scenario(tmp_path)
    target = skill.target
    evals = target / "evals"
    contract = read(evals / "autoimprove.json")
    contract["kinds"] = {"task": {"grader": "judge", "rubric": "Check the result."}}
    write(evals / "autoimprove.json", contract)
    _ = (target / "SKILL.md").write_text(skill.original + "Uppercase.\n")
    cut = tmp_path / "shorter.md"
    _ = cut.write_text(skill.original)
    entries: list[dict[str, object]] = []
    rows: dict[str, object] = {}
    for name, expected in (("upper", "ABC"), ("copy", "abc"), ("constant", "FIXED")):
        prompt = f"Return the {name} value."
        entries.append({"name": name, "kind": "task", "prompt": prompt, "family": name,
                        "expected_output": expected, "assertions": ["Preserve the data."]})
        rows[name] = {"input_hash": input_hash(prompt, {}), "criteria": [CRITERIA[0] | {"must": True}]}
    entries.append({"name": "unscored", "kind": "trigger", "prompt": "Route this."})
    write(evals / "evals.json", {"skill_name": target.name, "evals": entries})
    write(evals / "grading.json", {"version": 1, "cases": rows})
    review = ["review", "--target", str(target), "--out", str(tmp_path / "review.html")]
    status, page, error = bundle(review, tmp_path)
    assert status == 0, error
    status, _, error = bundle([*review, "--approve-cases", str(page["case_hash"])], tmp_path)
    assert status == 0, error
    before = snapshot(target)
    run = ["run", "--target", str(target), "--out", str(skill.out), "--model", "offline", "--harness", "command",
           "--command", str(PYTHON), "--command", str(FIXTURES / "compare_cut.py"), "--command", str(tmp_path)]
    args = [*run, "--compare-cut", str(cut)]
    preview = stopped(tmp_path, args, "cases-unapproved", bundle)
    assert mapping(preview["estimate"])["calls"] == 24
    assert preview["archive_hash"] == hashlib.sha256(BUNDLE.read_bytes()).hexdigest()
    assert sorted(mapping(mapping(preview["trial_plan"])["cases"])) == sorted(rows)
    approved = [*args, "--approve-cases", str(preview["case_hash"]), "--live", "--approve-budget"]
    _ = stopped(tmp_path, [*approved, "23"], "budget-unapproved", bundle)
    _ = stopped(tmp_path, [*approved, "24", "--search"], "partial-run", bundle)
    _ = stopped(tmp_path, [*["drift" if item == "offline" else item for item in approved], "24"], "cases-unapproved", bundle)
    assert read_events(tmp_path) == []

    status, result, error = bundle([*approved, "24"], tmp_path)
    assert status == 0, (result, error)
    assert result["plan_mode"] == "comparison" and result["search_eligible"] is False
    assert result["calls"] == 24 and result["exposed"] == sorted(rows)
    assert result["usage_complete"] is False
    pairs = cast(list[dict[str, object]], result["pairs"])
    assert len(pairs) == 6
    assert [(row["case_id"], row["repeat"]) for row in pairs if row["regressed"]] == [("upper", 1), ("upper", 2)]
    assert sum(float(str(row["before"])) for row in pairs) == sum(float(str(row["cut"])) for row in pairs)
    assert snapshot(target) == before
    record = read(skill.out / "comparison.json")
    assert record["phase"] == "complete" and len(cast(list[object], record["trials"])) == 12
    assert not (skill.out / "run.json").exists() and not (skill.out / "development.json").exists()
    _ = stopped(tmp_path, [*approved, "24"], "partial-run", bundle)
    _ = stopped(tmp_path, [*run, "--live", "--search"], "partial-run", bundle)
    events = read_events(tmp_path)
    assert Counter(event["role"] for event in events if event["role"] in ("task", "judge", "reflection")) == {
        "task": 12, "judge": 12}
    assert "Route this." not in json.dumps(events)

    # The built-in path must bind the judge model as well, before either version runs.
    tools = make_vendor_bin(skill, tmp_path, "codex", "normal")
    builtin = partial(call_cli, cli=BUNDLE, bin_dirs=(tools,))
    check = ["run", "--target", str(target), "--out", str(tmp_path / "builtin"), "--compare-cut", str(cut),
             "--harness", "codex", "--model", "offline", "--judge-model"]
    planned = stopped(tmp_path, [*check, "judge-a"], "cases-unapproved", builtin)
    grant = ["--approve-cases", str(planned["case_hash"]), "--approve-budget", "24", "--live"]
    drifted = stopped(tmp_path, [*check, "judge-b", *grant], "cases-unapproved", builtin)
    assert drifted["case_hash"] != planned["case_hash"] and not read_events(skill.out)


def test_too_small_for_a_study_and_no_access_to_reserved_cases(tmp_path: Path) -> None:
    scenario = make_scenario(tmp_path)
    target, out = scenario.target, scenario.out
    run = ["run", "--target", str(target), "--out", str(out), "--model", "offline", "--harness", "command",
           "--command", str(PYTHON), "--command", str(FIXTURES / "compare_cut.py"), "--command", str(tmp_path)]
    _ = (out / DRAFT_NAME).write_text(json.dumps(scenario.draft[:3]))
    _ = stopped(tmp_path, [*run, "--live", "--case", "t0"], "cases-too-few", bundle)
    _ = stopped(tmp_path, [*run, "--live", "--compare-cut", str(tmp_path / "cut.md")], "partial-run", bundle)

    sentinel = "NEVER-DISCLOSE-THIS"
    write(target / "evals/evals.json", {"skill_name": target.name, "evals": [
        {"name": sentinel, "kind": "task", "prompt": sentinel, "family": sentinel, "split": "holdout",
         "assertions": [sentinel]}]})
    args = [str(tmp_path / "fresh") if value == str(out) else value for value in run]
    status, data, error = bundle([*args, "--compare-cut", str(tmp_path / "cut.md"), "--live"], tmp_path)
    assert status == 1 and cli_error(error)["code"] == "evals-unreadable"
    assert sentinel not in error + json.dumps(data)
    assert not read_events(tmp_path) and not (tmp_path / "fresh/comparison.json").exists()
