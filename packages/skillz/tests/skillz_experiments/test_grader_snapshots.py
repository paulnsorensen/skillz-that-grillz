from __future__ import annotations

import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from in_process_claude import Spawn
from skillz_experiments import _runtime
from skillz_experiments._candidate import make_workspace, stage_task, write_outputs
from skillz_experiments.harness._final_files import snapshot_outputs
from skillz_experiments._contract import Grader, load_contract
from skillz_experiments._graders import command
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.run._need_suite import Suite
from skillz_experiments.run._need_trials import run_trials
from test_control_harness import CASE, SEED, claude_session, model_calls, schema_of
from test_graders import FakeJudge, JourneyTask, harness, journey_case, journey_contract
from test_skillz_tag_counter import NOTES, PORTABLE, RUNTIME, TARGET, LocalTask, deliver_tags


def _grader(script: str) -> Grader:
    return Grader("command", argv=(sys.executable, "-I", "-c", script))


# Like the Cheese router gate, compare the final snapshot with the original fixture.
# A grader without a separate snapshot directory sees the original file instead.
SNAPSHOT_GATE = """import json
from pathlib import Path
source = Path("input.txt")
output = Path("output")
current = output / source if output.is_dir() else source
unchanged = current.is_file() and current.read_bytes() == source.read_bytes()
print(json.dumps({"score": int(unchanged)}))
"""


def test_grading_preserves_an_empty_snapshot_after_deleting_the_only_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    case, candidate = journey_case(tmp_path, journey_contract(SNAPSHOT_GATE))
    workspace = make_workspace(tmp_path / "task")
    stage_task(workspace, None, case)
    assert snapshot_outputs(workspace) == {"input.txt": "hello\n"}
    (workspace / "input.txt").unlink()
    output = snapshot_outputs(workspace)
    assert output == {}

    judge = FakeJudge()
    result = harness(monkeypatch, JourneyTask(output), judge).evaluate(candidate, case, checks=CheckMemo())
    assert result["scores"] == {"command": 0.0, "judge": None}
    assert result["status"] == "gate-failed"
    assert judge.prompts == []


@pytest.mark.parametrize(("original", "final"), [
    ("hello\n", "hello\r\n"),
    ("hello\n", "hello\r"),
    ("hello\r\n", "hello\r\n"),
    ("café\n", "café\r\nline two\rline three\n"),
])
def test_run_graders_receive_exact_line_endings(tmp_path: Path, original: str, final: str) -> None:
    case, _ = journey_case(tmp_path, journey_contract(SNAPSHOT_GATE))
    case = replace(case, files={"input.txt": original})
    task = make_workspace(tmp_path / "task")
    stage_task(task, None, case)
    expected = final.encode("utf-8")
    if final != original:
        _ = (task / "input.txt").write_bytes(expected)

    argv = _grader(f"""import json
from pathlib import Path
source = Path("input.txt").read_bytes()
output = Path("output/input.txt").read_bytes()
exact = source == {original.encode("utf-8")!r} and output == {expected!r}
print(json.dumps({{"score": int(exact)}}))
""").argv
    files = snapshot_outputs(task)
    assert files == {"input.txt": final}
    assert command(JourneyTask(), argv, case, files)[0] == 1


def test_a_text_alias_is_not_replayed_and_invalidates_only_its_own_runtime(tmp_path: Path) -> None:
    candidate = SEED.with_frozen({RUNTIME: b"first", "scripts/other.pyz": b"other"})
    task = make_workspace(tmp_path / "task")
    (task / "scripts").mkdir()
    _ = (task / RUNTIME).write_bytes(b"first")
    _ = (task / "scripts/other.pyz").write_bytes(b"other")
    _ = (task / "copy.txt").write_bytes(b"first")
    files = snapshot_outputs(task, candidate)
    assert files.omitted_pyz
    output = tmp_path / "output"
    write_outputs(output, files)
    assert [path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file()] == ["scripts/other.pyz"]
    assert (output / "scripts/other.pyz").read_bytes() == b"other"


@pytest.mark.usefixtures("host_login", "claude_in_process")
@pytest.mark.parametrize("delivery", ["bundle", "missing", "altered", "zbuild", "alias-before"])
def test_need_grades_identical_deliveries_without_staging_the_control(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delivery: str) -> None:
    gate = load_contract(TARGET).grader("task").argv[-1]
    rules = replace(SEED.contract, kinds={"task": _grader(gate)})
    runtime = (TARGET / RUNTIME).read_bytes()
    candidate = replace(SEED, contract=rules, frozen={RUNTIME: runtime})
    request = "Count tags in Markdown notes."
    case = replace(CASE, identifier=PORTABLE, kind="task", request="/skillz " + request, files={NOTES: "Count tags."})
    suite = Suite(rules, (case,), {PORTABLE: request}, (), "test", ("task",))
    spawn = cast(Spawn, getattr(_runtime, "_spawn"))

    def task_output(command: list[str], cwd: Path, timeout: float, environment: dict[str, str],
                    input_text: str | None) -> subprocess.CompletedProcess[str]:
        if (cwd / NOTES).is_file() and "--model" in command:
            if input_text and input_text.endswith("\n" + request):
                assert not any((cwd / ".agents/skills").iterdir())
                assert not any(cwd.rglob("*.pyz"))
                assert set(cast(dict[str, object], schema_of(command)["properties"])) == {"result_json"}
                assert not any(word in input_text for word in ("skillz", "load_marker", "fromargs"))
            deliver_tags(cwd, delivery, runtime, stdlib=False)
        return spawn(command, cwd, timeout, environment, input_text)

    monkeypatch.setattr(_runtime, "_spawn", task_output)
    rows: list[dict[str, object]] = []
    with claude_session(tmp_path, "control") as (session, executable):
        monkeypatch.setattr(session.transports["task"], "sandbox", LocalTask().sandbox)
        run_trials(session, candidate, suite, rows, CheckMemo())
    controls = [call for call in model_calls(executable) if str(call["prompt"]).endswith("\n" + request)]
    assert len(controls) == 2
    assert all(set(cast(dict[str, str], call["staged"])) <= {".claude/skills"} for call in controls)
    expected = int(delivery == "bundle")
    assert [(row["arm"], row["score"]) for row in rows] == [("skill", expected), ("control", expected)] * 2
