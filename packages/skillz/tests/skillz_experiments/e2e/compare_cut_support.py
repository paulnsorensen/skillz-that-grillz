"""Prepare independent three-task comparisons. Always preview the grant with the installed archive."""
from __future__ import annotations

import hashlib
from functools import partial
from pathlib import Path

from case_rerun_support import CaseCli
from named_cases_support import stopped
from skillz_experiments._cases import mapping
from skillz_experiments._records import read, write
from skillz_experiments.run._need_suite import input_hash
from support import BUNDLE, CRITERIA, FIXTURES, PYTHON, Scenario, call_cli, make_scenario

TASKS = {"upper": "ABC", "copy": "abc", "constant": "FIXED"}
bundle = partial(call_cli, cli=BUNDLE)


def reviewed_cut(tmp_path: Path, review_cli: CaseCli) -> tuple[Scenario, Path]:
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
    for name, expected in TASKS.items():
        prompt = f"Return the {name} value."
        entries.append({"name": name, "kind": "task", "prompt": prompt, "family": name,
                        "expected_output": expected, "assertions": ["Preserve the data."]})
        rows[name] = {"input_hash": input_hash(prompt, {}), "criteria": [CRITERIA[0] | {"must": True}]}
    entries.append({"name": "unscored", "kind": "trigger", "prompt": "Route this."})
    write(evals / "evals.json", {"skill_name": target.name, "evals": entries})
    write(evals / "grading.json", {"version": 1, "cases": rows})
    review = ["review", "--target", str(target), "--out", str(tmp_path / "review.html")]
    status, page, error = review_cli(review, tmp_path)
    assert status == 0, error
    status, _, error = review_cli([*review, "--approve-cases", str(page["case_hash"])], tmp_path)
    assert status == 0, error
    return skill, cut


def command_run(skill: Scenario) -> list[str]:
    return ["run", "--target", str(skill.target), "--out", str(skill.out), "--model", "offline", "--harness", "command",
            "--command", str(PYTHON), "--command", str(FIXTURES / "compare_cut.py"), "--command", str(skill.out.parent)]


def approval(tmp_path: Path, run: list[str], cut: Path) -> list[str]:
    args = [*run, "--compare-cut", str(cut)]
    preview = stopped(tmp_path, args, "cases-unapproved", bundle)
    assert mapping(preview["estimate"])["calls"] == 24
    assert preview["archive_hash"] == hashlib.sha256(BUNDLE.read_bytes()).hexdigest()
    assert sorted(mapping(mapping(preview["trial_plan"])["cases"])) == sorted(TASKS)
    return [*args, "--approve-cases", str(preview["case_hash"]), "--live", "--approve-budget"]
