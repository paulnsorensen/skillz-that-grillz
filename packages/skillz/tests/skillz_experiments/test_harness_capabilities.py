"""Each adapter declares its capabilities as data, and every capability stop message and doc table derives from it."""
from __future__ import annotations

import json
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._budget import Budget
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError, load_cases
from skillz_experiments._contract import INVOCATION, Surface, parse
from skillz_experiments._intake import intake_contract
from skillz_experiments._scaffold import scaffold
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.evaluation._evaluator import _prompt  # pyright: ignore[reportPrivateUsage]
from skillz_experiments.harness import Configuration, run_with, supporting
from skillz_experiments.harness._capabilities import Capabilities
from skillz_experiments.harness._claude import ClaudeCode
from skillz_experiments.harness._claude._preflight import PREFLIGHT_CALLS
from skillz_experiments.harness._codex import Codex
from skillz_experiments.harness._command import Command
from skillz_experiments.harness._roles import ADAPTERS, adapter_class, capabilities
from skillz_experiments.harness._steps import claude_steps, codex_steps, journey_steps
from skillz_experiments.run._run import _check_arguments  # pyright: ignore[reportPrivateUsage]

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "packages/skillz/src"
REFERENCES = ROOT / "skills/skillz/references"
TABLE = re.compile(r"<!-- capabilities:start -->\n(.*?)<!-- capabilities:end -->", re.DOTALL)


def _mark(cell: bool) -> str:
    return "yes" if cell else "no"


def capability_table() -> str:
    """Render the adapter capability table of `experiment-harness.md` from the declared capabilities."""
    rows = ["| adapter | contract surface | capture judge | journey conversation | journey steps | effort | sandbox options "
            + "| control trial | routing probe |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for name in ADAPTERS:
        declared = capabilities(name)
        tools = declared.surface_tools
        surface = "every part" if tools is None else (
            "tools " + ", ".join(f"`{tool}`" for tool in sorted(tools)) if tools else "none")
        efforts = ", ".join(f"`{effort}`" for effort in declared.efforts) or "none"
        rows.append(f"| `{name}` | {surface} | {_mark(declared.capture)} | {_mark(declared.conversation)} | "
                    + f"{_mark(declared.steps is not None)} | {efforts} | {_mark(declared.sandbox_options)} | "
                    + f"{_mark(declared.control)} | {_mark(declared.routing)} |")
    return "\n".join(rows) + "\n"


@pytest.mark.ac("autoimprove-harness-neutral:AC-1")
def test_each_adapter_declares_one_capability_value_that_matches_its_class() -> None:
    for name in ADAPTERS:
        declared = capabilities(name)
        assert isinstance(declared, Capabilities), name
        assert declared.conversation == hasattr(adapter_class(name), "converse"), name
        assert declared.capture == hasattr(adapter_class(name), "view"), name
        assert Configuration.supports_conversation(name) is declared.conversation
    assert journey_steps(capabilities("claude").steps) is claude_steps
    assert journey_steps(capabilities("codex").steps) is codex_steps
    assert journey_steps(capabilities("command").steps) is None


@pytest.mark.ac("autoimprove-harness-neutral:AC-1")
def test_supporting_lists_the_adapters_whose_declared_capability_is_true() -> None:
    for feature in ("capture", "conversation", "efforts", "sandbox_options", "control", "routing"):
        assert supporting(feature) == [name for name in ADAPTERS if getattr(capabilities(name), feature)]
    assert supporting("conversation") == supporting("efforts") == ["claude", "codex"]
    assert supporting("sandbox_options") == ["claude"]
    assert supporting("control") == ["claude", "codex"]
    assert supporting("routing") == ["claude"]
    assert run_with(["claude", "codex"]) == "run with --harness claude or codex"
    assert run_with([]) == "no harness adapter supports it"


def _role_file(tmp_path: Path, document: dict[str, object]) -> Path:
    path = tmp_path / "harness.json"
    _ = path.write_text(json.dumps({"schema_version": 1} | document))
    return path


COMMAND_ROLE: dict[str, object] = {"adapter": "command", "identity": "fixture", "command": [sys.executable, "wrapper.py"]}


@pytest.mark.ac("autoimprove-harness-neutral:AC-2")
def test_the_offline_journey_stop_names_every_adapter_that_holds_a_conversation(tmp_path: Path) -> None:
    with pytest.raises(CodedError) as caught:
        _ = Configuration.preview_file(_role_file(tmp_path, COMMAND_ROLE), require_conversation=True)
    assert caught.value.code == "journey-unsupported"
    assert str(caught.value).endswith("run with --harness claude or codex")
    assert all(f" {name}" in str(caught.value) for name in supporting("conversation"))


@pytest.mark.ac("autoimprove-harness-neutral:AC-2")
def test_a_journey_case_on_a_command_task_role_stops_with_every_conversing_adapter(tmp_path: Path) -> None:
    wrapper = tmp_path / "wrapper.py"
    _ = wrapper.write_text("")
    config = _role_file(tmp_path, COMMAND_ROLE | {"command": [sys.executable, str(wrapper)]})
    rules = parse({"schema_version": 1, "status": "approved", "skill": "echo-skill", "invocation": "$echo-skill",
                   "kinds": {"journey": {"grader": "journey", "argv": ["python3", "-c", "print(1)"], "rubric": "r"}}},
                  "skill")
    item = {"id": "j1", "family": "j", "split": "train", "kind": "journey", "request": "Plan.", "brief": "Brief.",
            "max_turns": 2, "expected": {"must": ["asks"]}, "provenance": "test", "provider_approved": True}
    cases = tmp_path / "cases.json"
    _ = cases.write_text(json.dumps({"schema_version": 1, "cases": [item]}))
    case = load_cases(cases, rules.grader_types())[0]
    session = Configuration.load(config, "m").create("m", Budget(10, 120, 0), lambda: None)
    try:
        with pytest.raises(CodedError) as caught:
            _ = session.evaluate(Candidate({"SKILL.md": "seed"}, ("SKILL.md",), contract=rules), case, checks=CheckMemo())
    finally:
        session.close()
    assert caught.value.code == "journey-unsupported"
    assert str(caught.value).endswith("run with --harness claude or codex")


def _declare(monkeypatch: pytest.MonkeyPatch, adapter: type[Codex] | type[ClaudeCode] | type[Command], **fields: object) -> None:
    """Change the declared capabilities of one adapter class, so that a stop must follow the data, not a fixed name."""
    monkeypatch.setattr(adapter, "capabilities", replace(adapter.capabilities, **fields))


@pytest.mark.ac("autoimprove-harness-neutral:AC-3")
def test_the_capture_stop_names_the_adapters_that_declare_capture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(CodedError) as caught:
        _ = Configuration.preview_file(_role_file(tmp_path, COMMAND_ROLE), require_capture=True)
    assert caught.value.code == "contract-capture-unsupported"
    assert str(caught.value).endswith("run with --harness claude")
    _declare(monkeypatch, Codex, capture=True)
    with pytest.raises(CodedError) as widened:
        _ = Configuration.preview_file(_role_file(tmp_path, COMMAND_ROLE), require_capture=True)
    assert str(widened.value).endswith("run with --harness claude or codex")


def _capture_case(tmp_path: Path) -> tuple[Candidate, Case]:
    rules = parse({"schema_version": 1, "status": "approved", "skill": "echo-skill", "invocation": "Use {skill}.",
                   "kinds": {"shot": {"grader": "judge", "rubric": "r", "capture": ["python3", "-c", "print(1)"]}}},
                  "skill")
    item = {"id": "c1", "family": "c", "split": "train", "kind": "shot", "request": "Draw.",
            "expected": {"criteria": [{"id": "looks", "text": "It looks right."}]}, "provenance": "test",
            "provider_approved": True}
    cases = tmp_path / "cases.json"
    _ = cases.write_text(json.dumps({"schema_version": 1, "cases": [item]}))
    return Candidate({"SKILL.md": "seed"}, ("SKILL.md",), contract=rules), load_cases(cases, rules.grader_types())[0]


@pytest.mark.ac("autoimprove-harness-neutral:AC-3")
def test_a_direct_evaluate_of_a_capture_kind_on_a_command_judge_names_the_capture_adapters(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _declare(monkeypatch, Codex, capture=True)
    candidate, case = _capture_case(tmp_path)
    session = Configuration.load(_role_file(tmp_path, COMMAND_ROLE), "m").create("m", Budget(10, 120, 0), lambda: None)
    try:
        with pytest.raises(CodedError) as caught:
            _ = session.evaluate(candidate, case, checks=CheckMemo())
    finally:
        session.close()
    assert caught.value.code == "contract-capture-unsupported"
    assert str(caught.value).endswith("run with --harness claude or codex")


@pytest.mark.ac("autoimprove-harness-neutral:AC-3")
def test_the_run_option_stop_names_the_adapters_that_declare_the_option(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="apply only to --harness claude$"):
        _ = _check_arguments("codex", None, None, None, None, {"sandbox_seconds": 30})
    _declare(monkeypatch, Codex, sandbox_options=True)
    _declare(monkeypatch, ClaudeCode, sandbox_options=False, efforts=())
    with pytest.raises(ValueError, match="^--sandbox-read and --sandbox-seconds apply only to --harness codex$"):
        _ = _check_arguments("claude", None, None, None, None, {"sandbox_seconds": 30})
    with pytest.raises(ValueError, match="^--effort applies only to --harness codex$"):
        _ = _check_arguments("claude", None, None, None, None, {"effort": "high"})


@pytest.mark.ac("autoimprove-harness-neutral:AC-3")
@pytest.mark.parametrize("role, option, verb, before, additional_adapter, after", [
    ({"adapter": "codex"}, {"sandbox_seconds": 30}, "apply", "claude", Command, "claude or command"),
    (COMMAND_ROLE, {"sandbox_seconds": 30}, "apply", "claude", Codex, "claude or codex"),
    (COMMAND_ROLE, {"effort": "high"}, "applies", "claude or codex", None, "claude or codex")])
def test_the_role_option_stop_names_the_adapters_that_declare_the_option(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, role: dict[str, object], option: dict[str, object], verb: str,
        before: str, additional_adapter: type[Codex] | type[Command] | None, after: str) -> None:
    config = _role_file(tmp_path, role | option)
    with pytest.raises(ValueError, match=f"{verb} only to a {before} role$"):
        _ = Configuration.load(config, "m")
    if additional_adapter is not None:
        _declare(monkeypatch, additional_adapter, sandbox_options=True)
    with pytest.raises(ValueError, match=f"{verb} only to a {after} role$"):
        _ = Configuration.load(config, "m")


@pytest.mark.ac("autoimprove-harness-neutral:AC-3")
def test_the_surface_stop_names_each_adapter_that_runs_every_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _role_file(tmp_path, {"adapter": "codex"})
    with pytest.raises(CodedError) as caught:
        _ = Configuration.load(config, "m").create("m", Budget(10, 120, 0), lambda: None, None,
                                                   Surface(("WebFetch",)), {})
    full = [name for name in ADAPTERS if capabilities(name).surface_tools is None]
    assert str(caught.value).endswith("; " + run_with(full))
    _declare(monkeypatch, Codex, surface_tools=None)
    with pytest.raises(CodedError) as widened:
        _ = Configuration.load(_role_file(tmp_path, COMMAND_ROLE), "m").create(
            "m", Budget(10, 120, 0), lambda: None, None, Surface(("WebFetch",)), {})
    assert str(widened.value).endswith("; run with --harness claude or codex")


@pytest.mark.ac("autoimprove-harness-neutral:AC-10")
def test_preflight_calls_follow_the_claude_adapter_not_the_capture_capability(monkeypatch: pytest.MonkeyPatch) -> None:
    _declare(monkeypatch, Codex, capture=True)
    identity = {"task": {"adapter": "codex"}, "judge": {"adapter": "claude"}, "reflection": {"adapter": "command"}}
    assert Configuration.claude_preflight_calls(identity) == PREFLIGHT_CALLS
    _declare(monkeypatch, ClaudeCode, capture=False)
    assert Configuration.claude_preflight_calls(identity) == PREFLIGHT_CALLS


@pytest.mark.ac("autoimprove-harness-neutral:AC-4")
def test_no_source_string_hard_codes_a_harness_fix() -> None:
    pattern = re.compile(r"run with `?--harness claude|use the claude harness|apply only to (--harness|a) claude\b")
    found = [str(path.relative_to(SOURCE)) for path in sorted(SOURCE.rglob("*.py")) if pattern.search(path.read_text())]
    assert found == []


@pytest.mark.ac("autoimprove-harness-neutral:AC-5")
def test_the_docs_capability_table_matches_the_declared_capabilities() -> None:
    found = TABLE.search((REFERENCES / "experiment-harness.md").read_text())
    assert found is not None, "experiment-harness.md has no capabilities block"
    assert found.group(1) == capability_table()


@pytest.mark.ac("autoimprove-harness-neutral:AC-6")
def test_no_run_example_hard_codes_one_harness() -> None:
    guide = (REFERENCES / "autoimprove-run.md").read_text().splitlines()
    shared = next(line for line in guide if line.startswith("SHARED=("))
    lines = [line.replace('"${SHARED[@]}"', shared) for line in guide if 'skillz-experiment.pyz" run ' in line]
    assert lines, "autoimprove-run.md has no run example"
    assert [line for line in lines if '"${HARNESS[@]}"' not in line or "--harness " in line] == []


@pytest.mark.ac("autoimprove-harness-neutral:AC-7")
def test_the_scaffold_invocation_names_no_host_syntax(tmp_path: Path) -> None:
    skill = tmp_path / "demo"
    skill.mkdir()
    _ = (skill / "SKILL.md").write_text("---\nname: demo\ndescription: Demo.\n---\n# Demo\n")
    contract = cast(dict[str, object], json.loads(Path(str(scaffold(skill)["contract"])).read_text()))
    invocation = str(contract["invocation"])
    assert invocation == "Use the {skill} skill at {path}."
    assert not invocation.startswith(("/", "$"))


@pytest.mark.ac("autoimprove-harness-neutral:AC-7")
def test_a_run_without_a_contract_sends_the_plain_language_invocation(tmp_path: Path) -> None:
    skill = tmp_path / "demo"
    skill.mkdir()
    _ = (skill / "SKILL.md").write_text("---\nname: demo\ndescription: Demo.\n---\n# Demo\n")
    rules = intake_contract(skill)
    assert rules.source == "intake" and rules.invocation == INVOCATION
    case = Case("c", "f", "train", "Do it.", {}, {"answer": "y"}, "test", True, kind="task")
    prompt = _prompt(rules, "Return JSON.", case)
    assert prompt.splitlines()[0] == "Use the demo skill at .agents/skills/demo."
    assert "$demo" not in prompt
