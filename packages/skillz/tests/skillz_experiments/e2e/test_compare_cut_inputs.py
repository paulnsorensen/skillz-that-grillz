"""Reject judge drift, incomplete study drafts and reserved inputs before any calls."""
from __future__ import annotations

import json
from functools import partial
from pathlib import Path

from case_rerun_support import CaseCli, local_cli as local_cli
from compare_cut_support import bundle, command_run, reviewed_cut
from named_cases_support import stopped
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import write
from support import BUNDLE, call_cli, cli_error, make_scenario, make_vendor_bin, read_events


def test_builtin_judge_change_needs_fresh_approval(tmp_path: Path, local_cli: CaseCli) -> None:
    skill, cut = reviewed_cut(tmp_path, local_cli)
    tools = make_vendor_bin(skill, tmp_path, "codex", "normal")
    builtin = partial(call_cli, cli=BUNDLE, bin_dirs=(tools,))
    check = ["run", "--target", str(skill.target), "--out", str(tmp_path / "builtin"), "--compare-cut", str(cut),
             "--harness", "codex", "--model", "offline", "--judge-model"]
    planned = stopped(tmp_path, [*check, "judge-a"], "cases-unapproved", builtin)
    grant = ["--approve-cases", str(planned["case_hash"]), "--approve-budget", "24", "--live"]
    drifted = stopped(tmp_path, [*check, "judge-b", *grant], "cases-unapproved", builtin)
    assert drifted["case_hash"] != planned["case_hash"] and not read_events(skill.out)


def test_too_small_for_a_study_and_no_access_to_reserved_cases(tmp_path: Path) -> None:
    scenario = make_scenario(tmp_path)
    target, out = scenario.target, scenario.out
    run = command_run(scenario)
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
