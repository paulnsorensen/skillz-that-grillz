"""Skill creation names no host as the unstated default: host trees and call-site bases are labelled data."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from skillz_experiments._new_cli import prompt_rule

ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / "skills/skillz/SKILL.md"
LAYOUT = ROOT / "skills/skillz/references/harness-layout.md"
HOSTS = {"Claude Code", "Codex", "OMP", "Pi", "Zed Agent", "Cursor", "Copilot CLI", "Gemini CLI", "OpenCode"}


def _section(path: Path, heading: str) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start:end if end != -1 else len(text)]


def _layout_rows() -> dict[str, list[str]]:
    """Return the cells of each host row of the Layout table, keyed by host."""
    rows: dict[str, list[str]] = {}
    for line in _section(LAYOUT, "Layout").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.startswith("| ") and cells[0] in HOSTS:
            rows[cells[0]] = cells
    return rows


@pytest.mark.ac("creation-harness-neutral:AC-1")
def test_add_checks_a_name_collision_in_every_layout_tree_by_reference() -> None:
    step = next(line for line in _section(SKILL, "Mode: add").splitlines() if line.startswith("1. "))
    assert "`references/harness-layout.md § Layout`" in step
    assert re.findall(r"~/|\.claude|\.agents|\.codex", step) == []


@pytest.mark.ac("creation-harness-neutral:AC-2")
def test_layout_gives_each_host_a_user_tree_a_project_tree_and_a_primary_source() -> None:
    rows = _layout_rows()
    assert set(rows) == HOSTS
    for host, (_, user, project, _system, _base, source) in rows.items():
        assert "`" in user and "`" in project, host
        assert "https://" in source, host
    assert re.search(r"checked \d{4}-\d{2}-\d{2}", _section(LAYOUT, "Layout"))


@pytest.mark.ac("creation-harness-neutral:AC-3")
def test_repo_local_skills_names_each_layout_host_without_agents_project_discovery() -> None:
    lacking = {host for host, cells in _layout_rows().items() if ".agents/skills`" not in cells[2]}
    repo_local = _section(LAYOUT, "Repo-local skills")
    assert lacking == {"Claude Code"}
    assert all(host in repo_local for host in lacking)


@pytest.mark.ac("creation-harness-neutral:AC-7")
def test_layout_names_the_system_tree_of_each_host_that_has_one() -> None:
    system = {host: cells[3] for host, cells in _layout_rows().items()}
    assert "`/etc/claude-code/.claude/skills`" in system["Claude Code"]
    assert "`/etc/codex/skills`" in system["Codex"]
    assert "/etc/codex" not in _layout_rows()["Codex"][1]
    assert {host for host, cell in system.items() if cell == "none in the source"} == HOSTS - {"Claude Code", "Codex"}


@pytest.mark.ac("creation-harness-neutral:AC-4")
def test_the_new_cli_rule_resolves_the_call_site_against_the_skill_directory() -> None:
    assert "SKILL.md calls it with python3 scripts/<name>.pyz, a path relative to the skill directory. " in prompt_rule()
