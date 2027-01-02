"""A measurement of a skill without its runtime stops before the approval question."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, local_cli as local_cli
from compare_cut_support import command_run, reviewed_cut
from named_cases_support import setup, stopped
from support import read_events

RUNTIME = "scripts/fromargs.pyz"
CALL = f"Run `python3 -I {RUNTIME} run scripts/tags.py`.\n"


@pytest.mark.parametrize("command", ["run", "compare-cut"])
def test_no_approval_question_without_the_runtime(tmp_path: Path, local_cli: CaseCli, command: str) -> None:
    if command == "run":
        scenario, args = setup(tmp_path)
        guides = [scenario.target / "SKILL.md"]
    else:
        scenario, cut = reviewed_cut(tmp_path, local_cli)
        args = [*command_run(scenario), "--compare-cut", str(cut)]
        guides = [scenario.target / "SKILL.md", cut]
    for guide in guides:
        _ = guide.write_text(guide.read_text() + CALL)
    _ = stopped(tmp_path, args, "target-not-built", local_cli)
    assert not read_events(scenario.out)
    (scenario.target / "scripts").mkdir(exist_ok=True)
    _ = (scenario.target / RUNTIME).write_bytes(b"PK\x03\x04\x00")
    _ = stopped(tmp_path, args, "cases-unapproved", local_cli)
