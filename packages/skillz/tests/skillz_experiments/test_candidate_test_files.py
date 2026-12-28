"""Test files of a skill stay in the sandbox and leave the package count (skillz-test-files-uncounted)."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._candidate import FROZEN_FILE_LIMIT, FROZEN_TOTAL_LIMIT, PACKAGE_LIMIT, Candidate, is_test_file
from skillz_experiments._cases import Case, CodedError
from skillz_experiments._contract import parse
from skillz_experiments._intake import intake_contract
from skillz_experiments.harness._claude._settings import declared_names
from skillz_experiments.run._edit_plan import plan_edit
from skillz_experiments.run._plan import editable_files
from skillz_experiments.run._run import run
from skillz_experiments.search import Denylist, Leak, check
from skillz_contract import SKILLZ_CONTRACT

Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]


def _skill(root: Path, files: dict[str, int]) -> Path:
    """Write a skill at `root` with SKILL.md and each file of `files` at its size in characters."""
    root.mkdir()
    _ = (root / "SKILL.md").write_text("# skill\n", encoding="utf-8")
    for name, size in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text("x" * size, encoding="utf-8")
    return root


_SOURCES = {f"scripts/part{index}.mjs": 225_000 for index in range(4)}


@pytest.mark.ac("skillz-test-files-uncounted:AC-1")
def test_a_test_file_leaves_the_package_count_and_stays_in_the_sandbox(tmp_path: Path) -> None:
    root = _skill(tmp_path / "skill", _SOURCES | {"scripts/a.test.mjs": 200_000})
    candidate = Candidate.capture(root, [], SKILLZ_CONTRACT)
    assert "scripts/a.test.mjs" not in candidate.files
    assert candidate.frozen["scripts/a.test.mjs"] == b"x" * 200_000
    sandbox = tmp_path / "sandbox"
    candidate.materialize(sandbox)
    assert (sandbox / "scripts/a.test.mjs").read_text(encoding="utf-8") == "x" * 200_000


@pytest.mark.ac("skillz-test-files-uncounted:AC-1")
def test_a_skill_without_test_files_keeps_its_candidate_hash(tmp_path: Path) -> None:
    root = _skill(tmp_path / "skill", {"scripts/run.mjs": 10})
    candidate = Candidate.capture(root, [], SKILLZ_CONTRACT)
    assert candidate.frozen == {}
    assert candidate.identity == Candidate({"SKILL.md": "# skill\n", "scripts/run.mjs": "x" * 10}, (), SKILLZ_CONTRACT).identity


@pytest.mark.ac("skillz-test-files-uncounted:AC-1")
def test_a_test_file_is_never_an_editable_component(tmp_path: Path, make_target: Maker) -> None:
    target = make_target(tmp_path, helper=True)
    _ = (target / "scripts/echo_test.py").write_text("def test_echo():\n    pass\n", encoding="utf-8")
    seed = plan_edit(target, intake_contract(target), "prose+cli").seed
    assert "scripts/echo.py" in seed.editable
    assert "scripts/echo_test.py" not in seed.editable and "scripts/echo_test.py" in seed.frozen
    with pytest.raises(ValueError, match="existing editable components"):
        _ = Candidate.capture(target, ["scripts/echo_test.py"], SKILLZ_CONTRACT)
    contract = cast(dict[str, object], json.loads((target / "evals/autoimprove.json").read_text(encoding="utf-8")))
    _ = (target / "evals/autoimprove.json").write_text(json.dumps(contract | {"editable": ["SKILL.md", "scripts/echo_test.py"]}))
    with pytest.raises(CodedError, match="or a test file") as named:
        _ = plan_edit(target, intake_contract(target), "prose+cli")
    assert named.value.code == "editable-frozen"


@pytest.mark.ac("skillz-test-files-uncounted:AC-6")
def test_a_test_file_stays_under_the_frozen_limits() -> None:
    with pytest.raises(CodedError, match="scripts/a.test.mjs is 24.0 MiB") as one:
        _ = Candidate({"SKILL.md": "x"}, (), SKILLZ_CONTRACT, frozen={"scripts/a.test.mjs": bytes(FROZEN_FILE_LIMIT + 1)})
    many = {f"tests/{index}.bin": bytes(FROZEN_FILE_LIMIT) for index in range(FROZEN_TOTAL_LIMIT // FROZEN_FILE_LIMIT + 1)}
    with pytest.raises(CodedError, match="in total") as total:
        _ = Candidate({"SKILL.md": "x"}, (), SKILLZ_CONTRACT, frozen=many)
    assert one.value.code == total.value.code == "frozen-file-too-large"


@pytest.mark.ac("skillz-test-files-uncounted:AC-2")
@pytest.mark.parametrize("name", ["a.test.mjs", "scripts/a.test.mjs", "scripts/b.spec.ts", "test_x.py", "scripts/x_test.py",
                                  "tests/data.json", "scripts/tests/run.sh", "scripts/__tests__/a.js",
                                  "@sibling/kit/tests/a.md", "scripts/check.test.", "check.spec."])
def test_a_test_file_name_is_a_test_file(name: str) -> None:
    assert is_test_file(name)


@pytest.mark.ac("skillz-test-files-uncounted:AC-2")
@pytest.mark.parametrize("name", ["SKILL.md", "scripts/test.mjs", "scripts/latest.py", "scripts/contest.py",
                                  "scripts/test_x.js", "testing/a.py", "scripts/mytests/a.py", "references/spec.md",
                                  "fixtures/attest_case.py"])
def test_another_name_is_not_a_test_file(name: str) -> None:
    assert not is_test_file(name)


@pytest.mark.ac("skillz-test-files-uncounted:AC-7")
def test_a_surface_file_on_a_test_path_stays_text_and_keeps_its_host_run_scripts_read_only(tmp_path: Path) -> None:
    root = _skill(tmp_path / "skill", {"scripts/server.py": 10, "scripts/tool.py": 10})
    (root / "tests").mkdir()
    _ = (root / "tests/mcp.json").write_text('{"mcpServers": {"docs": {"command": "python3 scripts/server.py"}}}', encoding="utf-8")
    _ = (root / "tests/reviewer.md").write_text("---\nname: reviewer\n---\n", encoding="utf-8")
    _ = (root / "tests/run.sh").write_text("true\n", encoding="utf-8")
    contract = parse({"schema_version": 1, "status": "approved", "skill": "skill", "invocation": "$skill run",
                      "kinds": {"echo": {"grader": "exact-json"}},
                      "surface": {"mcp_config": "tests/mcp.json", "agents": ["tests/reviewer.md"]}}, "skill")
    candidate = Candidate.capture(root, [], contract)
    assert {"tests/mcp.json", "tests/reviewer.md"} <= candidate.files.keys()
    assert "tests/run.sh" in candidate.frozen
    assert editable_files(candidate.files, contract, "prose+cli", candidate.frozen.keys()) == ["SKILL.md", "scripts/tool.py"]


@pytest.mark.ac("skillz-test-files-uncounted:AC-7")
def test_a_declared_companion_guide_on_a_test_path_still_loads(tmp_path: Path) -> None:
    root = _skill(tmp_path / "skill", {"scripts/tool.py": 10, "tests/kit/smoke.py": 10})
    _ = (root / "tests/kit/SKILL.md").write_text("---\nname: kit\ndescription: Test companion.\n---\n", encoding="utf-8")
    contract = parse({"schema_version": 1, "status": "approved", "skill": "skill", "invocation": "$skill run",
                      "kinds": {"echo": {"grader": "exact-json"}}, "surface": {"companions": ["tests/kit"]}}, "skill")
    seed = Candidate.capture(root, [], contract)

    assert declared_names(contract.surface, seed.files).skills == frozenset({"kit"})
    assert "tests/kit/smoke.py" in seed.frozen
    assert editable_files(seed.files, contract, "prose+cli", seed.frozen.keys()) == ["SKILL.md", "scripts/tool.py"]


@pytest.mark.ac("skillz-test-files-uncounted:AC-8")
def test_small_text_tests_still_supply_seed_vocabulary(tmp_path: Path) -> None:
    root = _skill(tmp_path / "skill", {})
    tests = root / "tests"
    tests.mkdir()
    _ = (tests / "parser.test.mjs").write_text("Read sample.csv using fromargs and write output/report.md.", encoding="utf-8")
    _ = (tests / "binary").write_bytes(b"case-only.csv\x00")
    seed = Candidate.capture(root, ["SKILL.md"], SKILLZ_CONTRACT)
    case = Case("case-1", "family", "train", "Write output/report.md.", {"sample.csv": "", "case-only.csv": ""},
                {}, "echo", True)
    denylist = Denylist.build([case], seed=seed)

    assert "tests/parser.test.mjs" in seed.frozen
    assert check(denylist, seed.files, {"SKILL.md": "Use fromargs with sample.csv. Save to output/report.md."}) is None
    assert check(denylist, seed.files, {"SKILL.md": "Read case-only.csv."}) == Leak("fixture-name", "SKILL.md")


@pytest.mark.ac("skillz-test-files-uncounted:AC-3")
def test_a_package_over_the_limit_stops_with_a_code_the_total_and_the_largest_files(tmp_path: Path) -> None:
    root = _skill(tmp_path / "skill", _SOURCES | {"references/big.md": 200_000, "scripts/a.test.mjs": 200_000})
    with pytest.raises(CodedError) as stopped:
        _ = Candidate.capture(root, [], SKILLZ_CONTRACT)
    assert stopped.value.code == "package-too-large"
    message = str(stopped.value)
    assert f"{1_100_000 + len('# skill' + chr(10))} characters" in message and f"limit is {PACKAGE_LIMIT}" in message
    assert "scripts/part0.mjs (225000)" in message and "references/big.md (200000)" in message
    assert "a.test.mjs" not in message


@pytest.mark.ac("skillz-test-files-uncounted:AC-4")
@pytest.mark.usefixtures("host_login")
def test_run_stops_on_the_package_size_before_it_asks_for_case_approval(tmp_path: Path, make_target: Maker,
                                                                       write_draft: Drafter) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    (target / "references").mkdir()
    for index in range(5):
        _ = (target / f"references/part{index}.md").write_text("x" * 230_000, encoding="utf-8")
    with pytest.raises(CodedError) as stopped:
        _ = run(target, out, "local-test", edit="prose")
    assert stopped.value.code == "package-too-large"
    assert not (out / "cases.json").exists()
