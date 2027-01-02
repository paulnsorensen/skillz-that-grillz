"""The trace summary of each outcome: the turns, the tool calls, and the skill files that the task agent read."""
from __future__ import annotations

import json
import stat
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from claude_run import run
from conftest import JudgedRun
from in_process_claude import in_process_claude
from skillz_experiments._budget import Budget
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case
from skillz_experiments._records import read, write
from skillz_experiments.evaluation import Reply, evaluate
from skillz_experiments.harness import Configuration
from skillz_experiments.harness._claude import ClaudeCode
from skillz_experiments.harness._claude._facts import trial_facts
from skillz_experiments.harness._codex import Codex
from skillz_experiments.run._export_outcome import export_outcome
from skillz_experiments.run._record_fields import record_outcomes
from test_codex_journey import fake_codex
from test_journey import contract, fake_claude, journey_case

MODEL = "claude-test-model"
GUIDE = "GUIDE_SENTINEL is line one.\nThis is line two.\n"
GATE = ["python3", "-I", "-c", 'import json;print(json.dumps({"score": 1}))']
Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
Approver = Callable[..., tuple[str, int]]

pytestmark = pytest.mark.usefixtures("host_login", "claude_in_process", "headroom_off")


def journey_draft(out: Path) -> None:
    """Turn each drafted task case into a journey case."""
    path = out / "cases.draft.json"
    cases = cast(list[dict[str, object]], json.loads(path.read_text()))
    for case in cases:
        case |= {"kind": "journey", "brief": "wants a plan", "max_turns": 3, "expected": {
            "must": ["a plan"], **cast(dict[str, object], case["expected"])}}
    _ = path.write_text(json.dumps(cases))


@pytest.fixture(autouse=True)
def sandbox_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pass the free isolation probe and the journey gate without an OS sandbox."""
    def sandbox(self: ClaudeCode, workspace: Path, argv: list[str], seconds: int | None = None) -> tuple[int, str, str]:
        del self, workspace, seconds
        return 0, '{"score": 1}' if argv == GATE else "isolation-ok\n", ""

    monkeypatch.setattr(ClaudeCode, "sandbox", sandbox)


@pytest.mark.ac("gh-917:AC-1")
@pytest.mark.ac("gh-917:AC-2")
@pytest.mark.ac("gh-917:AC-3")
@pytest.mark.parametrize(("kind", "grader"), [
    ("task", {"grader": "judge", "rubric": "Grade the answer."}),
    ("task", {"grader": "exact-json"}),
    ("journey", {"grader": "journey", "argv": GATE, "rubric": "Grade the talk."}),
], ids=["judged-task", "code-scored-task", "journey"])
def test_each_outcome_of_a_run_holds_what_the_task_agent_read_and_no_content(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, kind: str, grader: dict[str, object]) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    for path in (target / "SKILL.md", target / "evals/autoimprove.json"):
        _ = path.write_text(path.read_text().replace("echo-skill", "skillz"))
    write(target / "evals/autoimprove.json", read(target / "evals/autoimprove.json") | {"kinds": {kind: grader}})
    (target / "references").mkdir()
    _ = (target / "references/guide.md").write_text(GUIDE)
    target = target.rename(target.with_name("skillz"))
    _ = write_draft(out)
    install = in_process_claude
    if kind == "journey":
        journey_draft(out)
        install = fake_claude  # A journey talks to a live process.
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps(
        {"schema_version": 1, "adapter": "claude", "command": [str(install(tmp_path, "reads"))]}))
    configuration = Configuration.load(config, MODEL)
    case_hash, calls = approvals(target, out, MODEL, configuration=configuration)

    _ = run(target, out, MODEL, live=True, configuration=configuration, approve_cases=case_hash, approve_budget=calls)

    skill = (target / "SKILL.md").read_text().rstrip("\n")
    expected = {"agent_turns": 1, "model_turns": 4, "tool_calls": 5, "shell_commands": 3, "skill_files": [
        {"path": "SKILL.md", "bytes": len(skill.encode()), "whole": True},
        {"path": "references/guide.md", "bytes": len(f"     1→{GUIDE.splitlines()[0]}".encode()), "whole": False}],
        "other_reads": 2}
    recorded = record_outcomes(read(out / "run.json"))
    assert recorded and [item["trace_summary"] for item in recorded] == [expected] * len(recorded)
    assert [export_outcome(item)["trace_summary"] for item in recorded] == [expected] * len(recorded)
    assert "SENTINEL" not in json.dumps([item["trace_summary"] for item in recorded])


@pytest.mark.ac("gh-917:AC-1")
def test_a_harness_that_reports_only_commands_leaves_the_rest_unknown(judged: JudgedRun) -> None:
    _ = judged.start()

    for item in record_outcomes(read(judged.out / "run.json")):
        assert item["trace_summary"] == {
            "agent_turns": 1, "model_turns": None, "tool_calls": None, "shell_commands": 1,
            "skill_files": [{"path": "SKILL.md", "bytes": None, "whole": None}], "other_reads": None}


def codex_events(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, events: list[dict[str, object]]) -> None:
    """Install a codex whose `exec` prints `events` and writes an answer."""
    stream = tmp_path / "events.jsonl"
    _ = stream.write_text("".join(json.dumps(event) + "\n" for event in events))
    fake = tmp_path / "bin/codex"
    fake.parent.mkdir()
    _ = fake.write_text(
        "#!/bin/sh\n/bin/cat >/dev/null\n"
        + 'while [ $# -gt 0 ]; do if [ "$1" = "--output-last-message" ]; then out=$2; fi; shift; done\n'
        + f'/bin/cat {stream}\necho "{{}}" > "$out"\n')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(fake.parent))


@pytest.mark.ac("gh-917:AC-1")
def test_a_codex_task_counts_its_items_and_reads_the_output_that_codex_reports(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = ".agents/skills/echo-skill"
    items: list[dict[str, object]] = [
        {"type": "reasoning", "text": "think"},
        {"type": "command_execution", "command": f"/bin/bash -lc 'cat {root}/SKILL.md'", "aggregated_output": "seed\n",
         "exit_code": 0, "status": "completed"},
        {"type": "command_execution", "command": f"/bin/bash -lc 'cat {root}/references/gone.md'", "aggregated_output": "no file",
         "exit_code": 1, "status": "failed"},
        {"type": "file_change", "changes": [{"path": "out.md", "kind": "add"}], "status": "completed"},
        {"type": "agent_message", "text": "done"}]
    codex_events(tmp_path, monkeypatch, [{"type": "item.completed", "item": {"id": str(index), **item}}
                                         for index, item in enumerate(items)])
    case = Case(identifier="c", family="c", split="train", request="Echo.", files={}, expected={}, provenance="test",
                provider_approved=True)
    adapter = Codex("offline-test", Budget(2, 120, 0), lambda: None)
    try:
        result = adapter.invoke("go", Candidate({"SKILL.md": "seed"}, ("SKILL.md",), contract=contract()), case)
        assert "trace_summary" not in adapter.invoke("judge this")
    finally:
        adapter.close()

    assert result["trace_summary"] == {
        "agent_turns": 1, "model_turns": None, "tool_calls": 3, "shell_commands": 2,
        "skill_files": [{"path": "SKILL.md", "bytes": 5, "whole": True}], "other_reads": 0}


@pytest.mark.ac("gh-917:AC-3")
def test_a_codex_journey_counts_the_work_of_every_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_codex(tmp_path, monkeypatch, "ok")
    case, candidate = journey_case(tmp_path, contract(), 2)
    transport = Codex("offline-test", Budget(2, 120, 0), lambda: None)
    try:
        result = transport.converse("first", candidate, case, False, lambda _rows: Reply("next", False))
    finally:
        transport.close()

    assert result["trace_summary"] == {
        "agent_turns": 2, "model_turns": None, "tool_calls": 4, "shell_commands": 4,
        "skill_files": [{"path": "SKILL.md", "bytes": 4, "whole": True}] * 2, "other_reads": 2}


SKILL = Candidate({"SKILL.md": "seed\n", "references/a.md": "alpha\nend\n", "references/b.md": "beta\n"}, ("SKILL.md",),
                  contract=contract())
ROOT = ".agents/skills/echo-skill"
NUMBERED = "     1\talpha\n     2\tend"


def shell(command: str, output: str | None, error: bool = False) -> dict[str, object]:
    return {"tool": "Bash", "input": {"command": command}, "output": output, "error": error}


def file_row(path: str, size: int | None, whole: bool | None) -> dict[str, object]:
    return {"path": path, "bytes": size, "whole": whole}


@pytest.mark.ac("gh-917:AC-1")
@pytest.mark.parametrize(("calls", "rows", "other"), [
    ([shell(f"cat {ROOT}/references/a.md {ROOT}/references/b.md", "alpha\nend\nbeta")],
     [file_row("references/a.md", 10, True), file_row("references/b.md", 5, True)], 0),
    ([shell(f"cat {ROOT}/references/*.md | head -n 2", "alpha\nend")],
     [file_row("references/a.md", 10, True), file_row("references/b.md", None, False)], 0),
    ([shell(f"sed -n '1,1p' {ROOT}/references/a.md", "alpha"), shell(f"grep -n end {ROOT}/references/a.md", "2:end")],
     [file_row("references/a.md", 5, False)] * 2, 0),
    ([shell(f"cd {ROOT} && ls", "SKILL.md"), shell("cat references/b.md", "beta"), shell("cd /tmp", ""), shell("cat references/b.md", "beta")],
     [file_row("references/b.md", 4, True)], 1),
    ([{"tool": "Read", "input": {"file_path": f"/w/{ROOT}/references/a.md"}, "output": NUMBERED, "error": False}],
     [file_row("references/a.md", len(NUMBERED), True)], 0),
    ([shell(f"cat {ROOT}/references/gone.md {ROOT}/references/a.md", "cat: gone\nalpha\nend", True),
      shell(f"cat {ROOT}/references/b.md", "denied", True)], [file_row("references/a.md", 10, True)], 0),
    ([{"tool": "Skill", "input": {"skill": "echo-skill"}, "output": "Launching skill", "error": False}],
     [file_row("SKILL.md", None, None)], 0),
    ([shell(f"cat {ROOT}/SKILL.md", None)], [file_row("SKILL.md", None, None)], 0),
    ([shell(f"python3 {ROOT}/SKILL.md; ls | grep seed; sed -i s/a/b/ {ROOT}/SKILL.md", "seed")], [], 0),
    ([shell("cat skills/echo-skill/SKILL.md", "seed"), {"tool": "Grep", "input": {"path": f"{ROOT}/SKILL.md"}, "output": "x", "error": False}],
     [], 2),
], ids=["two-files", "glob-and-pipe", "parts", "kept-directory", "line-numbers", "failed", "skill-tool", "no-output",
        "not-a-read", "not-the-staged-skill"])
def test_a_read_row_claims_only_what_the_output_proves(
        calls: list[dict[str, object]], rows: list[dict[str, object]], other: int) -> None:
    summary = evaluate.trace_summary(calls, SKILL, agent_turns=1)

    assert (summary["skill_files"], summary["other_reads"]) == (rows, other)


@pytest.mark.ac("gh-917:AC-1")
def test_a_claude_message_with_no_id_leaves_the_model_turns_unknown() -> None:
    final: dict[str, object] = {"type": "result"}
    case = Case(identifier="c", family="c", split="train", request="Go.", files={}, expected={}, provenance="test", provider_approved=True)
    known: list[dict[str, object]] = [{"type": "assistant", "message": {"id": name, "content": []}} for name in ("m1", "m1", "m2")]
    silent: dict[str, object] = {"type": "assistant", "message": {"content": []}}

    found = [cast(dict[str, object], trial_facts(final, events, None, case)["trace_summary"])["model_turns"]
             for events in ([*known, final], [*known, silent, final])]

    assert found == [2, None]
    assert "trace_summary" not in trial_facts(final, [*known, final], None, None)
