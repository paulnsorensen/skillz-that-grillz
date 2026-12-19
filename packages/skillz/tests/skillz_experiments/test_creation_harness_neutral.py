"""Skill creation names no host as the unstated default: host trees and call-site bases are labelled data."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from skillz_experiments._new_cli import prompt_rule

ROOT = Path(__file__).resolve().parents[4]
SKILL = ROOT / "skills/skillz/SKILL.md"
LAYOUT = ROOT / "skills/skillz/references/harness-layout.md"
HOSTS = {"Antigravity", "Claude Code", "Codex", "OMP", "Pi", "Zed Agent", "Cursor", "Copilot CLI", "Gemini CLI", "OpenCode"}
# Tree roots that the Layout table must still name; `_tree_roots` reads the full set from the table.
KNOWN_ROOTS = {"~", ".claude", ".agents", ".codex", ".gemini", ".cursor", ".github", ".omp", ".pi", ".opencode", "/etc",
               "$CODEX_HOME"}


def _section(path: Path, heading: str) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    return text[start:end if end != -1 else len(text)]


def _table_rows() -> list[list[str]]:
    """Return the cells of each body row of the Layout table, in file order, after a check of its header and delimiter."""
    lines = _section(LAYOUT, "Layout").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("|"))
    end = next((i for i in range(start, len(lines)) if not lines[i].startswith("|")), len(lines))
    header, delimiter, *body = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines[start:end]]
    assert header[0] == "Host" and len(header) == 6, header
    assert len(delimiter) == len(header) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in delimiter), delimiter
    return body


def _layout_rows() -> dict[str, list[str]]:
    """Return the cells of each host row of the Layout table, keyed by host."""
    return {cells[0]: cells for cells in _table_rows()}


def _tree_roots() -> set[str]:
    """Return the root of each path in the user, project, and system columns: dot or underscore folders, `~`, and env or absolute roots."""
    roots: set[str] = set()
    for cells in _table_rows():
        spans: list[str] = re.findall(r"`([^`]+)`", " ".join(cells[1:4]))
        for span in spans:
            parts = re.split(r"[/\\]", span)
            roots |= {part for part in parts if part.startswith((".", "_"))}
            if parts[0] == "~" or parts[0].startswith(("$", "%")):
                roots.add(parts[0])
            elif parts[0] == "" and len(parts) > 1:
                roots.add("/" + parts[1])
    return roots


@pytest.mark.ac("gh-820:AC-1")
@pytest.mark.ac("gh-820:AC-2")
@pytest.mark.parametrize("arguments", ["", "test skills/cheese"])
def test_portability_warning_survives_argument_substitution(arguments: str) -> None:
    lines = _section(SKILL, "Shared protocol").splitlines()
    (row,) = (line for line in lines if line.startswith("| **Portability** |"))
    assert row.replace("$ARGUMENTS", arguments) == row
    assert "host-specific argument variable" in row
    assert "text after the skill name" in row


@pytest.mark.ac("creation-harness-neutral:AC-1")
def test_add_checks_a_name_collision_in_every_layout_tree_by_reference() -> None:
    section = _section(SKILL, "Mode: add")
    step = section[section.index("\n1. "):section.index("\n2. ")]
    roots = _tree_roots()
    assert KNOWN_ROOTS <= roots
    assert "no collision in `skills/` or in a tree of `references/harness-layout.md § Layout`" in step
    assert [root for root in sorted(roots) if root in step] == []


@pytest.mark.ac("creation-harness-neutral:AC-2")
def test_layout_gives_each_host_one_complete_row_with_a_path_base_and_a_primary_source() -> None:
    rows = _table_rows()
    assert sorted(cells[0] for cells in rows) == sorted(HOSTS)
    for cells in rows:
        assert len(cells) == 6 and all(cells), cells[0]
        host, user, project, _system, base, source = cells
        assert "`" in user and "`" in project, host
        assert "https://" in source, host
        assert not base.startswith("unverified") or re.fullmatch(r"unverified; \S.+", base), host
    intro = _section(LAYOUT, "Layout").split("\n| Host |")[0]
    assert re.search(r"checked \d{4}-\d{2}-\d{2}", intro)


@pytest.mark.ac("creation-harness-neutral:AC-3")
def test_repo_local_skills_names_exactly_the_layout_hosts_without_agents_project_discovery() -> None:
    lacking = {host for host, cells in _layout_rows().items() if ".agents/skills`" not in cells[2]}
    repo_local = _section(LAYOUT, "Repo-local skills")
    named = {host for host in HOSTS if re.search(rf"(?<!\w){re.escape(host)}(?!\w)", repo_local)}
    assert lacking == {"Claude Code"}
    assert named == lacking


@pytest.mark.ac("creation-harness-neutral:AC-7")
def test_layout_names_the_system_tree_of_each_host_that_has_one() -> None:
    system = {host: cells[3] for host, cells in _layout_rows().items()}
    assert "`/etc/claude-code/.claude/skills`" in system["Claude Code"]
    assert "`/etc/codex/skills`" in system["Codex"]
    assert "`/etc/opencode/skills`" in system["OpenCode"]
    assert "/etc/codex" not in _layout_rows()["Codex"][1]
    with_system = {"Claude Code", "Codex", "OpenCode"}
    assert {host for host, cell in system.items() if cell == "none in the source"} == HOSTS - with_system


@pytest.mark.ac("creation-harness-neutral:AC-4")
def test_the_new_cli_rule_resolves_the_call_site_against_the_skill_directory() -> None:
    rule = prompt_rule()
    assert "SKILL.md calls it with python3 scripts/<name>.pyz, a path relative to the skill directory. " in rule
    assert "resolve that path against the directory of SKILL.md, not the shell working directory. " in rule