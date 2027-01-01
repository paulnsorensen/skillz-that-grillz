"""The routing probe on a fake Claude: what it stages, when it stops the child, and what counts as a start."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from _need_journey_skill import MODEL, lines
from _need_skill import write_json, write_skill
from skillz_experiments._budget import Budget
from skillz_experiments._candidate import Candidate
from skillz_experiments._intake import intake_contract
from skillz_experiments.harness import Configuration
from test_journey import fake_claude

pytestmark = pytest.mark.usefixtures("host_login")

STUBS = {"sorter": 'Sorts "files": fast.'}


def probe(tmp_path: Path, prompt: str) -> tuple[dict[str, object], Path, Budget]:
    target = write_skill(tmp_path)
    candidate = Candidate.capture(target, [], intake_contract(target))
    executable = fake_claude(tmp_path, "ok")
    config = tmp_path / "harness.json"
    write_json(config, {"schema_version": 1, "adapter": "claude", "command": [str(executable)]})
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    budget = Budget(5, 120, reserve=0)
    harness = Configuration.load(config, MODEL).create(MODEL, budget, lambda: None, out)
    try:
        return harness.route(prompt, (candidate, STUBS)), executable, budget
    finally:
        harness.close()


@pytest.mark.parametrize("prompt,started", [
    pytest.param("weekly report [fake:skill=skillz]", True, marks=pytest.mark.ac("gh-933:AC-36")),
    pytest.param("skillz skillz [fake:text]", False, marks=pytest.mark.ac("gh-933:AC-36")),
    pytest.param("sort these [fake:skill=sorter]", False, marks=pytest.mark.ac("gh-933:AC-36")),
    pytest.param("list the files [fake:bash]", False, marks=pytest.mark.ac("gh-933:AC-36")),
])
def test_only_a_skill_tool_use_of_the_measured_skill_is_a_start(tmp_path: Path, prompt: str, started: bool) -> None:
    result, _, budget = probe(tmp_path, prompt)

    assert result["started"] is started
    assert budget.calls == 1


@pytest.mark.ac("gh-933:AC-35")
def test_the_probe_stages_the_catalog_sends_the_raw_prompt_and_stops_at_the_first_tool_use(tmp_path: Path) -> None:
    prompt = "weekly report [fake:skill=skillz]"

    _, executable, _ = probe(tmp_path, prompt)

    [call] = lines(executable.with_name("claude.route.log"))
    staged = cast(dict[str, str], call["skills"])
    assert call["message"] == prompt
    assert set(staged) == {"skillz/SKILL.md", "sorter/SKILL.md"}
    assert "Write reports." in staged["skillz/SKILL.md"]
    assert staged["sorter/SKILL.md"] == '---\nname: "sorter"\ndescription: "Sorts \\"files\\": fast."\n---\n'
    assert not executable.with_name("claude.ran-on").exists()
