"""Review the authored cases and refuse unapproved changes through the installed archive."""
from __future__ import annotations

from pathlib import Path

from compare_cut_support import approval, bundle, command_run, reviewed_cut
from named_cases_support import stopped
from support import read_events, snapshot


def test_refusals_do_not_spend_or_consume_the_comparison_grant(tmp_path: Path) -> None:
    skill, cut = reviewed_cut(tmp_path, bundle)
    before = snapshot(skill.target)
    run = command_run(skill)
    approved = approval(tmp_path, run, cut)
    _ = stopped(tmp_path, [*approved, "23"], "budget-unapproved", bundle)
    _ = stopped(tmp_path, [*approved, "24", "--search"], "partial-run", bundle)
    _ = stopped(tmp_path, [*["drift" if item == "offline" else item for item in approved], "24"], "cases-unapproved", bundle)
    assert approval(tmp_path, run, cut) == approved
    assert snapshot(skill.target) == before
    assert read_events(tmp_path) == []
