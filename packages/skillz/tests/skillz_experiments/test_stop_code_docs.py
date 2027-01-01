"""Keep the operator's stop-code reference in sync with the CLI package."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "packages/skillz/src/skillz_experiments"
SKILL = ROOT / "skills/skillz"
REFERENCE = "references/stop-codes.md"
ROUTE = f"- `{REFERENCE}` — a run reports a coded stop."
CONSTRUCTORS = {"Stop", "CodedError"}

# These wrappers re-emit caught codes without introducing new ones.
FORWARDED = {
    ("_evals_format.py", "_journey", "CodedError"),
    ("_intake.py", "_case", "CodedError"),
    ("run/_run.py", "_prepare", "Stop"),
    ("run/_session.py", "_seed_frozen", "Stop"),
    ("run/_session.py", "_open_rebuilder", "Stop"),
}


def _name(node: ast.AST) -> str:
    return node.id if isinstance(node, ast.Name) else ""


def _calls(node: ast.AST, names: set[str]) -> list[ast.Call]:
    return [call for call in ast.walk(node) if isinstance(call, ast.Call) and _name(call.func) in names]


def _assigned(scope: ast.Module | ast.FunctionDef, name: str) -> ast.expr:
    values = [stmt.value for stmt in scope.body if isinstance(stmt, ast.Assign)
              and any(_name(target) == name for target in stmt.targets)]
    assert len(values) == 1, f"Expected one assignment to {name}"
    return values[0]


def _literal(node: ast.AST) -> str:
    assert isinstance(node, ast.Constant) and isinstance(node.value, str), ast.unparse(node)
    return node.value


def _dynamic(
    path: str, tree: ast.Module, owner: ast.FunctionDef, constructor: str, arg: ast.expr,
) -> set[str]:
    expression = ast.unparse(arg)
    site = (path, owner.name, constructor)
    match path, owner.name, expression:
        case "run/_stop.py", "check_timeout", "_CHECK_TIMEOUT_CODES[arm]":
            table = _assigned(tree, "_CHECK_TIMEOUT_CODES")
            assert isinstance(table, ast.Dict)
            return {_literal(value) for value in table.values}
        case "_cases.py", "case_criteria" | "journey_expected", "code":
            return {_literal(_assigned(owner, "code"))}
        case "_cases.py", "_entries", "code":
            # Follow the helper's code argument back to each caller in this module.
            callers = [fn for fn in tree.body if isinstance(fn, ast.FunctionDef) and _calls(fn, {"_entries"})]
            assert callers, "No callers for the journey entry validator"
            return {
                _literal(_assigned(fn, "code") if _name(call.args[2]) == "code" else call.args[2])
                for fn in callers for call in _calls(fn, {"_entries"})
            }
        case _ if expression == "error.code" and site in FORWARDED:
            return set()
        case _:
            raise AssertionError(f"Unresolved code at {path}:{arg.lineno}: {expression}")


def _inherited_codes(tree: ast.Module, path: str) -> set[str]:
    codes: set[str] = set()
    for cls in (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)):
        if not any(_name(base) in CONSTRUCTORS for base in cls.bases):
            continue
        for call in ast.walk(cls):
            if not isinstance(call, ast.Call) or ast.unparse(call.func) != "super().__init__":
                continue
            arg = call.args[0]
            # Stop passes along the code supplied at its call site.
            if (path, cls.name, _name(arg)) != ("run/_stop.py", "Stop", "code"):
                codes.add(_literal(arg))
    return codes


def _emitted_codes() -> set[str]:
    codes: set[str] = set()
    for file in sorted(SOURCE.rglob("*.py")):
        path = file.relative_to(SOURCE).as_posix()
        tree = ast.parse(file.read_text(encoding="utf-8"), filename=path)
        codes.update(_inherited_codes(tree, path))
        # Most calls have literal codes. Only named functions own dynamic sites.
        owners = {id(node): fn for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
                  for node in _calls(fn, CONSTRUCTORS)}
        for call in _calls(tree, CONSTRUCTORS):
            arg = call.args[0] if call.args else next(kw.value for kw in call.keywords if kw.arg == "code")
            if isinstance(arg, ast.Constant):
                codes.add(_literal(arg))
            else:
                assert id(call) in owners, f"Unresolved code at {path}:{call.lineno}"
                codes.update(_dynamic(path, tree, owners[id(call)], _name(call.func), arg))
    return codes


def _classified(name: str) -> set[str]:
    path = SOURCE / "harness/_claude/_constants.py"
    value = _assigned(ast.parse(path.read_text(encoding="utf-8")), name)
    assert isinstance(value, ast.Call) and _name(value.func) == "frozenset"
    entries = value.args[0]
    assert isinstance(entries, ast.Set)
    return {_literal(entry) for entry in entries.elts}


def _rows(section: str) -> set[str]:
    rows = re.findall(r"^\| `([a-z][a-z0-9-]*)`\s*\|\s*[^|\n]+\|\s*[^|\n]+\|$", section, re.M)
    assert len(rows) == len(set(rows)), "Duplicate stop-code row"
    return set(rows)


def _assert_codes(documented: set[str], emitted: set[str]) -> None:
    missing, invented = emitted - documented, documented - emitted
    assert not (missing or invented), f"Missing codes: {sorted(missing)}; undocumented by source: {sorted(invented)}"


def test_stop_code_reference_matches_emitted_codes() -> None:
    guide = SKILL / REFERENCE
    assert guide.is_file(), f"Missing operator guide: {REFERENCE}"
    stops, notices = guide.read_text(encoding="utf-8").split("\n## Notices\n")
    emitted = _emitted_codes()
    notice_codes = _classified("NOTICE_CODES")
    terminal_codes = _classified("TERMINAL_CODES")
    assert terminal_codes <= emitted - notice_codes
    _assert_codes(_rows(stops), emitted - notice_codes)
    _assert_codes(_rows(notices), emitted & notice_codes)
    assert notice_codes <= emitted


def test_skill_routes_coded_stops_to_reference() -> None:
    assert ROUTE in (SKILL / "SKILL.md").read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("code", ["cases-gain-unreachable", "baseline-check-timeout", "winner-check-timeout"])
def test_missing_stop_row_is_rejected(code: str) -> None:
    stops = _rows((SKILL / REFERENCE).read_text(encoding="utf-8").split("\n## Notices\n")[0])
    with pytest.raises(AssertionError, match=re.escape(f"Missing codes: ['{code}']")):
        _assert_codes(stops - {code}, _emitted_codes() - _classified("NOTICE_CODES"))


def test_invented_stop_row_is_rejected() -> None:
    stops = _rows((SKILL / REFERENCE).read_text(encoding="utf-8").split("\n## Notices\n")[0])
    with pytest.raises(AssertionError, match=re.escape("undocumented by source: ['not-a-skillz-stop']")):
        _assert_codes(stops | {"not-a-skillz-stop"}, _emitted_codes() - _classified("NOTICE_CODES"))


def test_baseline_approval_includes_unchanged_committed_draft() -> None:
    guide = (SKILL / "references/experiments.md").read_text(encoding="utf-8").split("## Questions", 1)[1]
    baseline = guide.split("2. Baseline approval:", 1)[1].split("3. Search budget approval:", 1)[0]
    assert "committed in Git" in baseline and "reused unchanged" in baseline and "contract is approved" in baseline
    assert "approve the whole set and the baseline calls together" in baseline and "ask only" not in baseline


def test_saved_case_examples_use_the_installed_runner_and_supported_grader() -> None:
    guide = (SKILL / "references/experiments.md").read_text(encoding="utf-8")
    replay = guide.split("### Replay\n", 1)[1].split("### Rerun", 1)[0]
    rerun = guide.split("### Rerun one development case\n", 1)[1].split("### Promotion replay", 1)[0]
    runner = 'python3 "$SKILLZ/scripts/skillz-experiment.pyz"'
    for arm in ("seed", "winner"):
        assert f"{runner} replay RUN --case ID --arm {arm}" in replay
    assert "seed|winner" not in replay
    assert f"{runner} rerun RUN --target" in rerun
    assert "judge grader without capture" in rerun


def test_audit_stop_preserves_the_approved_grading_contract() -> None:
    guide = (SKILL / REFERENCE).read_text(encoding="utf-8")
    row = next(line for line in guide.splitlines() if line.startswith("| `contract-audit-unsupported` |"))
    assert "runner does not support audit-graded kinds" in row
    assert "review and approve a revised contract" in row
