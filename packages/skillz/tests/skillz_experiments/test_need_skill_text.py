"""The `need` mode of skills/skillz: the CLI lists the command, and the skill text holds each step that only an agent can run."""
from __future__ import annotations

from pathlib import Path

import pytest

from skillz_experiments._cli import main

SKILL = Path(__file__).resolve().parents[4] / "skills/skillz"


def _section(name: str, heading: str) -> str:
    """Return the text under one `##` or `###` heading, with each run of white space as one space."""
    text = (SKILL / name).read_text(encoding="utf-8")
    assert f"\n{heading}\n" in text, f"{name} has no heading {heading}"
    body = text.split(f"\n{heading}\n", 1)[1]
    level = heading.split(" ", 1)[0]
    return " ".join(body.split(f"\n{level} ", 1)[0].split())


@pytest.mark.ac("gh-933:AC-22")
def test_the_cli_and_the_mode_table_list_need(capsys: pytest.CaptureFixture[str]) -> None:
    try:
        _ = main(["--help"])
    except SystemExit as error:
        assert not error.code
    listed = capsys.readouterr().out
    assert any(line.strip("│ ").split()[:1] == ["need"] for line in listed.splitlines()), listed
    assert "\n| `need <path>` |" in (SKILL / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.ac("gh-933:AC-23")
def test_the_need_mode_drafts_the_rows_and_asks_one_approval_before_a_live_run() -> None:
    draft = _section("references/need.md", "### 2. Draft the missing rows")
    assert "`criteria`" in draft and "`control_prompt`" in draft and "get the user's review" in draft
    approval = _section("references/need.md", "### 3. Ask one approval")
    assert "Ask ONE approval for the suite and the call budget." in approval
    assert "Do not start a live run before the user approves." in approval
    kinds = _section("references/need.md", "## Kinds and routing")
    assert "Run the kind `task` alone by default." in kinds
    assert "`--kind <journey kind>` only when the user asks" in kinds
    assert "`--routing` only when the user asks" in kinds


@pytest.mark.ac("gh-933:AC-25")
def test_add_writes_a_family_before_the_approval_and_runs_need_after_its_improve_pass() -> None:
    steps = _section("SKILL.md", "## Mode: add")
    family, improve, need, deploy = (steps.index(text) for text in
                                     ("Give each task case a `family`", "Run `improve` on the new file",
                                      "Run the `need` steps on the task cases", "deploy step ("))
    assert family < improve < need < deploy
    # A case that changes after the user approved the set needs a new approval, so no later step writes the family.
    assert "Write a `family`" not in steps
    assert "`add` wrote it before the user approved the set" in _section("references/need.md", "## After add")


@pytest.mark.ac("gh-933:AC-26")
def test_add_writes_the_record_and_shows_the_report_before_the_deploy_step() -> None:
    steps = _section("SKILL.md", "## Mode: add")
    assert "Write the record to `evals/need.json` and show the report before the deploy step." in steps
    after = _section("references/need.md", "## After add")
    assert "`evals/need.json`" in after and "Show the report before the deploy step." in after


@pytest.mark.ac("gh-933:AC-27")
def test_add_asks_the_user_about_a_skill_that_is_not_needed_or_harmful() -> None:
    asked = "If the answer is `not-needed` or `harmful`, ask the user whether to deploy. Do not decide for the user."
    assert asked in _section("SKILL.md", "## Mode: add")
    assert asked in _section("references/need.md", "## After add")


@pytest.mark.ac("gh-933:AC-28")
def test_add_continues_to_deploy_when_the_user_declines_the_approval() -> None:
    assert "If the user declines the approval, continue and report that no measurement ran." in _section(
        "SKILL.md", "## Mode: add")
    after = _section("references/need.md", "## After add")
    assert "continue to the deploy step. Report that no measurement ran." in after


def test_only_a_current_not_needed_report_offers_a_shortcut() -> None:
    report = _section("references/need.md", "### 5. Report")
    assert "Only offer a prompt shortcut if this completed run reports `not-needed` on these cases." in report
    assert "same skill, case set, harness and model" in report
    assert "Never offer it for `harmful`" in report
    assert "If the user declines, stop the shortcut work." in report
    assert "consent to discuss a cut, not to edit, spend or deploy" in report
    assert "follow § Mode: improve in `SKILL.md` to propose one cut" in report


def test_three_original_tasks_use_one_paired_preview() -> None:
    improve = _section("SKILL.md", "## Mode: improve")
    assert "a new skill with exactly three original, reviewed, unreserved tasks" in improve
    cut = _section("references/improve.md", "## Compare one cut")
    assert "exactly three original, reviewed task cases" in cut
    assert "Compare one instruction cut" in cut
    assert "one combined preview" in cut and "`run --compare-cut`" in cut
    assert "Keep `comparison.json` private." in cut
    assert "Do not switch methods" in cut
    guide = _section("references/autoimprove-run.md", "## Compare one instruction cut")
    assert '--compare-cut "$CUT" --out "$OUT"' in guide and "combined `estimate.calls`" in guide


def test_a_shortcut_cannot_trade_a_regression_for_a_smaller_body() -> None:
    cut = _section("references/improve.md", "## Compare one cut")
    assert "one contiguous deletion" in cut and "outside the target" in cut
    assert "Never use a `need` result as the baseline." in cut
    assert "approval for the cases and the combined call limit" in cut
    assert "If any task gets worse, keep the last verified version." in cut
    assert "Reject even one lost pass or broken safeguard." in cut
    assert "Missing evidence means unverified." in cut
    assert "Report typing and run tokens separately" in cut
    assert "including tool calls and results" in cut
    assert "approval before applying" in cut
    assert "Start from the verified cut the author accepted and applied." in cut
    assert "Keep the original reviewed tasks and grading." in cut
    assert "Measure both versions again" in cut
    assert "Never reuse a measurement receipt or spending approval." in cut

@pytest.mark.ac("gh-933:AC-23")
def test_the_need_mode_states_what_routing_a_journey_brief_and_a_gate_change() -> None:
    kinds = _section("references/need.md", "## Kinds and routing")
    assert "`--routing` changes the suite hash." in kinds
    assert "Choose one form for a skill and keep it." in kinds
    assert "Only the opening request of a journey reaches the control arm as the reviewed text." in kinds
    assert "The report cannot detect it." in kinds
    assert "rejects a selected journey check that requires another skill." in kinds
    assert "Review criteria and gate commands yourself:" in kinds
    assert "does not infer requirements from text or commands." in kinds


@pytest.mark.ac("gh-933:AC-24")
def test_the_need_mode_says_what_a_keep_replaces() -> None:
    run = _section("references/need.md", "### 4. Run")
    assert "replaces only the record of the same harness, model, kinds, and exact case set" in run
    assert "Add `--no-keep`" in run
    stops = _section("references/need.md", "## Stop codes")
    assert all(f"`need-record{name}`" in stops for name in ("-newer", "s-locked", "s-read-only"))
