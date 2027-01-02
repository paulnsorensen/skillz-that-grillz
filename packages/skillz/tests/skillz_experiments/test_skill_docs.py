"""Guard tests over the skillz documentation: mode table, audit lens, mode steps, and sentence length."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[4]
SKILL_DIR = ROOT / "skills/skillz"
SKILL = SKILL_DIR / "SKILL.md"
EXPERIMENTS = SKILL_DIR / "references/experiments.md"
OFFLOAD = SKILL_DIR / "references/offload.md"
RUN_GUIDE = SKILL_DIR / "references/autoimprove-run.md"
README = ROOT / "README.md"
EVAL_MODEL = ROOT / "docs/research/skillz-eval-model.md"


def _table(text: str, header: str) -> list[list[str]]:
    """Return the body rows of the markdown table whose header row starts with `header`."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"| {header}"))
    rows: list[list[str]] = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip().strip("|").split("|")])
    return rows


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}.*?(?=^## |\Z)", text, re.M | re.S)
    assert match is not None, heading
    return match[0]


def _modes(path: Path) -> dict[str, list[str]]:
    return {row[0].strip("`").split(" ")[0]: row for row in _table(path.read_text(), "Mode")}


def _aliases() -> dict[str, list[str]]:
    return {mode: re.findall(r"`([^`]+)`", row[1]) for mode, row in _modes(SKILL).items()}


@pytest.mark.ac("skillz-measure-command:AC-1")
def test_mode_table_has_measure_and_autoimprove_with_experiment_alias() -> None:
    aliases = _aliases()
    assert "experiment" not in aliases
    assert aliases["autoimprove"] == ["experiment"]
    assert aliases["improve"] == ["optimize", "tighten"]
    assert aliases["measure"] == []
    readme = _modes(README)
    assert list(readme) == list(aliases)
    assert "Also accepts `experiment`." in readme["autoimprove"][1]
    for rows in (readme, _modes(SKILL)):
        assert rows["measure"][0] == "`measure <path>`"
    routing = _routing(SKILL.read_text())
    assert "references/experiments.md" in routing and "`measure`" in routing


def _routing(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("For `autoimprove`"))


@pytest.mark.ac("skillz-measure-command:AC-2")
def test_frontmatter_and_sidecar_list_every_mode() -> None:
    frontmatter = SKILL.read_text().split("---\n")[1]
    lists = cast(list[str], re.findall(r"<(\w+(?:\|\w+)+)>", frontmatter))
    assert [words.split("|") for words in lists] == [list(_modes(SKILL))] * 2, "description, then argument-hint"
    assert '"measure this skill"' in frontmatter
    short = next(line for line in (SKILL_DIR / "agents/openai.yaml").read_text().splitlines() if "short_description" in line)
    assert "measure" in short and "autoimprove" in short


def _mode_words(text: str) -> list[str]:
    """Return each word that follows a typed `/skillz` or `$skillz`, with or without a code span around it."""
    return cast(list[str], re.findall(r"(?<![\w.~})-])[/$]skillz\s+([\w-]+)", text))


@pytest.mark.parametrize(("text", "words"), [
    ("Run /skillz test now, or `$skillz need x`.", ["test", "need"]),
    ("Type /skillz\nmeasure skills/a", ["measure"]),
    ("`/skillz` checks skills/skillz and skills/skillz again", []),
])
def test_mode_words_need_no_code_span(text: str, words: list[str]) -> None:
    assert _mode_words(text) == words


@pytest.mark.ac("skillz-measure-command:AC-5")
def test_author_text_names_only_modes_of_the_table() -> None:
    aliases = _aliases()
    known = {*aliases, *(alias for names in aliases.values() for alias in names)}
    paths = [README, EVAL_MODEL, *PROSE_FILES]
    found = {str(path.relative_to(ROOT)): _mode_words(path.read_text()) for path in paths}
    assert {name: unknown for name, words in found.items() if (unknown := sorted(set(words) - known))} == {}
    for path in (README, EVAL_MODEL):
        line = next(line for line in path.read_text().splitlines() if "Did my edit help?" in line and "/skillz" in line)
        assert _mode_words(line) == ["measure"]
    assert "measure" in _mode_words(README.read_text().split("## Modes")[0])
    for name in ("need.md", "stop-codes.md"):
        uses = cast(list[tuple[str, str]], re.findall(r"Use `(\w+)` or `(\w+)` for handoffs", (SKILL_DIR / "references" / name).read_text()))
        assert uses and all(set(pair) <= known for pair in uses), name


def _measure_rules() -> str:
    """Return the `measure` rules that open the run guide, before step 1."""
    return RUN_GUIDE.read_text().split("\n## 1. ")[0].partition("For `measure`")[2]


@pytest.mark.ac("skillz-measure-command:AC-3")
def test_measure_runs_the_guide_once_without_an_edit() -> None:
    assert "`references/autoimprove-run.md`, not the shared protocol. `measure` stops after step 3" in SKILL.read_text()
    rules = _measure_rules()
    assert "steps 1 to 3" in rules and "Never edit the skill, even where step 1 offers a fix" in rules
    assert "a rule for an `autoimprove` run also applies to a `measure` run" in RUN_GUIDE.read_text().split("\n## 1. ")[0]
    step = _section(RUN_GUIDE.read_text(), "3. Measure once")
    assert "`$OUT/report.json`" in step and "--search" not in step


@pytest.mark.ac("skillz-measure-command:AC-4")
def test_measure_links_each_comparison_of_the_guide() -> None:
    titles = cast(list[str], re.findall(r"^#{2,3} (.+)$", RUN_GUIDE.read_text(), re.M))
    headings = {title.lower().replace(" ", "-").replace(".", "") for title in titles}
    links = cast(list[str], re.findall(r"\]\(#([\w-]+)\)", _measure_rules()))
    assert {"compare-two-reviewed-baselines-privately", "compare-one-instruction-cut", "check-named-cases"} <= set(links)
    assert set(links) <= headings
    assert "previous version on the same cases" in _measure_rules()
    assert "Compare before you search" in _measure_rules()
    row = next(line for line in EVAL_MODEL.read_text().splitlines() if line.startswith("| Did my edit help?"))
    assert "both baselines are reviewed" in row


@pytest.mark.ac("skillz-measure-command:AC-4")
@pytest.mark.ac("skillz-measure-command:AC-6")
def test_measure_asks_about_follow_ups_before_the_first_preview() -> None:
    rules = _measure_rules()
    asked = rules.partition("Before the first preview, ask one question")[2].partition("\n- ")[0]
    assert "compare an edit with this version" in asked and "search from this baseline" in asked
    yes, _, no = asked.partition("If yes, ")[2].partition("If no, ")
    assert "[pin the runner](#compare-two-reviewed-baselines-privately)" in yes and "reviewed plan" in yes
    assert "ordinary baseline supports neither follow-up" in no
    assert "approves no cases and no spending" in no
    assert rules.index("ask one question") < rules.index("Follow steps 1 to 3")
    assert "follow-up question" in _section(EXPERIMENTS.read_text(), "Questions").split("\n1. ")[0]


@pytest.mark.ac("skillz-measure-command:AC-6")
def test_measure_stops_before_search_unless_the_user_asks() -> None:
    rules = _measure_rules()
    assert "Stop after the report" in rules and "Search only when the user asks" in rules
    assert "reviewed baseline" in rules and "separate approval of the search budget" in rules
    assert "continue at step 4" in rules
    assert "\n## 4. Decide on search" in RUN_GUIDE.read_text()


def test_audit_lens_has_prose_row_citing_long_sentences(limits: tuple[int, int]) -> None:
    advisory, maximum = limits
    row = next(r for r in _table(SKILL.read_text(), "Lens") if r[0].startswith("**Prose (ASD-STE100)"))
    assert "inspect-skill.pyz" in row[2]
    assert "long_sentences" in row[2]
    assert f"over {maximum} words" in row[2] and f"({advisory + 1} to {maximum} words)" in row[2]
    assert "Report passive voice and multi-instruction sentences as findings." in row[2]
    assert "long_sentences" not in row[0] + row[1]


def _steps(section: str) -> list[str]:
    return cast(list[str], re.findall(r"^\d+\. .*?(?=^\d+\. |^Done means|\Z)", section, re.M | re.S))


@pytest.mark.parametrize(("mode", "subject"), [("add", "`SKILL.md`"), ("improve", "the target file")])
def test_add_improve_steps_run_prose_check_on_their_subject(mode: str, subject: str) -> None:
    source = SKILL.parent / "references/improve.md" if mode == "improve" else SKILL
    section = _section(source.read_text(), f"Mode: {mode}")
    step = next(text for text in _steps(section) if "prose check" in text)
    assert subject in step
    assert "each changed reference" in step
    assert "before you report" in step


def test_shared_prose_check_names_inspector_limit_and_references(limits: tuple[int, int]) -> None:
    advisory, maximum = limits
    match = re.search(r"^## Prose check.*?(?=^## |\Z)", SKILL.read_text(), re.M | re.S)
    assert match is not None
    items = _steps(match[0])
    assert len(items) == 3
    assert "inspect-skill.pyz" in items[0] and "SKILL.md" in items[0]
    assert f"over {maximum} words" in items[1]
    assert f"`advisory_sentences` entry ({advisory + 1} to {maximum} words)" in items[1]
    assert "procedural step" in items[1]
    assert f"{maximum} words" in items[2] and f"{advisory} words for a procedural step" in items[2]
    assert "by hand" in items[2]


def test_no_contract_step_offers_judge_only_or_draft_contract() -> None:
    section = _section(EXPERIMENTS.read_text(), "No contract")
    choices = cast(list[str], re.findall(r"^\d+\. .*?(?=^\d+\. |^\S|\Z)", section, re.M | re.S))
    assert len(choices) == 2
    assert "judge-only" in choices[0] and "`judge`" in choices[0] and "powerful model" in choices[0]
    assert "approved" not in choices[0]
    assert "find" in choices[1].lower() and "draft" in choices[1].lower() and "contract" in choices[1].lower()
    ask = section.splitlines().index(next(line for line in section.splitlines() if line.startswith("1. ")))
    assert any("ask the user" in line for line in section.splitlines()[:ask])
    assert "Draft a contract" in choices[0]
    tail = section.split(choices[1])[1]
    assert 'Save every drafted contract with `"status": "draft"`, for both choices.' in tail
    assert "until the user approves" in tail and '`"status": "approved"` only after the user approves' in tail


@pytest.mark.ac("skillz-pragmatic-autoimprove:AC-17")
def test_autoimprove_docs_ask_at_most_three_questions_and_name_at_most_seven_concepts() -> None:
    text = EXPERIMENTS.read_text()
    concepts = re.findall(r"^- \*\*.+?\*\*:", _section(text, "Concepts"), re.M)
    questions = re.findall(r"^\d+\. ", _section(text, "Questions"), re.M)
    assert 1 <= len(concepts) <= 7
    assert len(questions) == 3
    asked = [line for line in _section(text, "Questions").splitlines() if re.match(r"^\d+\. ", line)]
    assert not [line for line in asked if re.search(r"\b(keys?|tokens?|manifests?|contracts?)\b", line, re.I)]


def _long(path: Path, inspector: ModuleType, maximum: int) -> list[dict[str, int]]:
    lines = path.read_text().splitlines()
    start = 0
    if lines and lines[0] == "---":
        start = next(i for i, line in enumerate(lines[1:], 1) if line == "---") + 1
    sentences = cast(Callable[[list[str], int], list[dict[str, int]]], getattr(inspector, "prose_sentences"))
    return [hit for hit in sentences(lines, start) if hit["words"] > maximum]


# Table cells are exempt: the inspector flushes sentences on `|`.
PROSE_FILES = [SKILL, *sorted((SKILL_DIR / "references").glob("*.md"))]


def test_skill_prose_has_no_sentence_over_limit(inspector: ModuleType, limits: tuple[int, int]) -> None:
    offenders = {str(path.relative_to(SKILL_DIR)): hits for path in PROSE_FILES if (hits := _long(path, inspector, limits[1]))}
    assert len(PROSE_FILES) > 1
    assert offenders == {}


@pytest.mark.ac("skill-helper-tests-ci:AC-3")
@pytest.mark.ac("skill-helper-tests-ci:AC-4")
@pytest.mark.parametrize(
    ("packaged", "alpha", "beta"),
    [(False, "test_cli.py", "test_cli.py"), (True, "test_alpha_cli.py", "test_beta_cli.py")],
)
def test_documented_helper_tests_collect_and_name_a_failure(tmp_path: Path, packaged: bool, alpha: str, beta: str) -> None:
    _, heading, steps = OFFLOAD.read_text().partition("### Verify helpers with pytest\n")
    assert heading, "The offload reference needs runnable helper test steps"
    example = re.search(r"^```python\n(.*?)^```$", steps, re.M | re.S)
    assert example is not None
    command = "python -m pytest --import-mode=importlib skills/*/tests"
    assert f"```bash\n{command}\n```" in steps

    def run_checks() -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_ADDOPTS": "-v --color=no",
        }
        return subprocess.run(
            ["bash", "-c", command], cwd=tmp_path, env=env,
            capture_output=True, text=True, check=False, timeout=15,
        )

    for name, filename in (("alpha", alpha), ("beta", beta)):
        skill = tmp_path / "skills" / name
        (skill / "tests").mkdir(parents=True)
        if packaged:
            (skill / "tests/__init__.py").touch()
        _ = (skill / "tests" / filename).write_text(example[1])
        (skill / "scripts").mkdir()
        _ = (skill / "scripts/cli.py").write_text("import sys\nprint(sum(1 for _ in sys.stdin))\n")
        passing = run_checks()
        assert passing.returncode == 0, passing.stdout + passing.stderr
        assert f"skills/alpha/tests/{alpha}::test_counts_lines PASSED" in passing.stdout
        if name == "beta":
            assert f"skills/beta/tests/{beta}::test_counts_lines PASSED" in passing.stdout
            assert "2 passed" in passing.stdout
        else:
            assert "1 passed" in passing.stdout

    _ = (tmp_path / "skills/beta/scripts/cli.py").write_text("print(1)\n")
    failing = run_checks()
    assert failing.returncode == 1, failing.stdout + failing.stderr
    assert f"skills/alpha/tests/{alpha}::test_counts_lines PASSED" in failing.stdout
    assert f"skills/beta/tests/{beta}::test_counts_lines FAILED" in failing.stdout
    assert "1 failed, 1 passed" in failing.stdout


@pytest.mark.ac("gh-298:AC-1")
def test_experiments_documents_code_enforced_fixture_and_case_rules() -> None:
    text = EXPERIMENTS.read_text()
    for needle in ("text_map", "answer.json", "AGENTS.md", "CLAUDE.md", ".fixture", "expected_output", "assertions", "evals/files/"):
        assert needle in text, needle
    for phrase in ("defaults to an empty string", "stops the seed", "at any depth", "must name that directory", "a part that starts with a dot",
                   "does not clear a hidden part"):
        assert phrase in text, phrase
    assert re.search(r"holdout split alone needs (6|six) scored cases", text)


@pytest.mark.ac("gh-756:AC-19")
def test_experiments_documents_stops_and_approvals() -> None:
    text = EXPERIMENTS.read_text()
    data_codes = {row[0].strip("`") for row in _table(text, "Code | Data on stdout")}
    error_codes = {row[0].strip("`") for row in _table(text, "Code | Meaning")}
    assert {"development-incomplete", "tokens-not-ready"} <= data_codes
    assert {"review-changed", "development-unresolved"} <= error_codes

    # Include the procedure below Questions, where the old command bypassed the approval order.
    instructions = text.split("| Code | Data on stdout", 1)[0].replace("\\\n", " ")
    assert not re.search(r"^.*\brun\b.*--live\b", instructions, re.M)
    asked = _steps(_section(text, "Questions"))
    assert "baseline" in asked[1] and "cases" in asked[1] and "together" in asked[1]
    assert "search" in asked[2] and "only when" in asked[2]


@pytest.mark.ac("gh-920:AC-3")
def test_plan_and_reviewed_run_share_the_measurement_arguments() -> None:
    text = (SKILL_DIR / "references/autoimprove-run.md").read_text()
    assert 'SHARED=(--target "$TARGET" --model "$MODEL" "${HARNESS[@]}")' in text
    assert 'plan --multi-pass "${SHARED[@]}" --draft' in text
    assert 'run "${SHARED[@]}" --out "$OUT" --reviewed-plan "$REVIEW"' in text
    assert 'run "${SHARED[@]}" --out "$OUT" --live' in text
    assert "stop before spending" in text and "Never drop flags" in text
    reuse = text.split("**Reuse reviewed cases**", 1)[1].split("Use the named-case procedure", 1)[0]
    assert "same pinned runner" in reuse and "preview.review_hash_covers" in reuse
    assert "every measurement flag" in reuse and "repeat the offline `plan --multi-pass` before spending" in reuse


def test_ordinary_token_pass_starts_without_live() -> None:
    text = (SKILL_DIR / "references/autoimprove-run.md").read_text()
    two_passes = _section(text, "Improve in two passes").replace("\\\n", " ")
    command = re.search(r'^python3 .*\brun\b.*--out "\$OUT_TOKENS".*$', two_passes, re.M)
    assert command is not None
    assert "--search --objective tokens" in command[0]
    assert "--live" not in command[0]
