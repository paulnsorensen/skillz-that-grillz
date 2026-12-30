"""Content tests: each mode that designs an eval set asks its forks one at a time and gets one approval of the set."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

SKILL_DIR = Path(__file__).resolve().parents[4] / "skills/skillz"
SKILL = SKILL_DIR / "SKILL.md"
DESIGN = SKILL_DIR / "references/eval-design.md"
POINTER = "eval design reference that `SKILL.md` lists"

pytestmark = pytest.mark.ac("skillz-eval-set-review:AC-11")


def _section(path: Path, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}.*?(?=^## |\Z)", path.read_text(encoding="utf-8"), re.M | re.S)
    assert match is not None, heading
    return re.sub(r"\s+", " ", match[0])


def test_add_improve_and_wedge_reach_the_design_steps_through_evals_first() -> None:
    rule = _section(SKILL, "Evals first")
    assert "To add or change a case, follow `references/eval-design.md`." in rule
    assert rule.index("references/eval-design.md") < rule.index("Copy `evals/`") < rule.index("diff -r")
    for mode in ("add", "improve", "wedge"):
        assert "§ Evals first" in _section(SKILL, f"Mode: {mode}"), mode
    assert "- `references/eval-design.md` —" in _section(SKILL, "References")


def test_autoimprove_asks_the_forks_before_the_draft_and_approves_the_page() -> None:
    run = SKILL_DIR / "references/autoimprove-run.md"
    draft = _section(run, "1. Check the cases")
    assert POINTER in draft
    assert draft.index(POINTER) < draft.index("Have a fresh agent draft cases") < draft.index("$OUT/cases.design.json")
    cost = _section(run, "2. Check the cost")
    assert "The stop names a review page in `page`." in cost
    assert "Do not ask about each case." in cost
    assert POINTER in _section(SKILL_DIR / "references/experiments.md", "Questions")


def test_a_fork_is_asked_alone_with_its_four_parts() -> None:
    ask = _section(DESIGN, "2. Ask one fork at a time")
    assert "Ask a fork before you write any case that depends on its answer." in ask
    assert "Put one fork in one message, then wait for the answer." in ask
    assert re.findall(r"\d\. \*\*(\w+)\*\*:", ask) == ["Today", "Example", "Options", "Pick"]
    assert "Do not send forks as a table or as a list of short labels." in ask
    assert "A question from the user is not an answer." in ask
    assert "It returns each fork to its parent with all four parts." in ask


def test_no_fork_means_no_question() -> None:
    find = _section(DESIGN, "1. Find the forks")
    assert "With no forks, go to § 3. Do not invent a question." in find
    assert "decide it yourself and record it" in find


def test_the_whole_set_gets_one_approval_that_names_the_page_and_the_hash() -> None:
    approve = _section(DESIGN, "4. Get one approval of the whole set")
    assert "Skip this section when you add or change no case." in approve
    assert "Give the user the path of the page and the full `case_hash` in one message." in approve
    assert "Do not ask about each case or each family." in approve
    assert "Never approve a hash for the user." in approve
    assert "**A delegated run** returns the page path and the full hash to its parent. It never records an approval." in approve
