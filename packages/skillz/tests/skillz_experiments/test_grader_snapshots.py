from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

from skillz_experiments._candidate import make_workspace, stage_task
from skillz_experiments.harness._final_files import snapshot_outputs
from skillz_experiments._contract import Grader
from skillz_experiments._graders import command
from skillz_experiments.evaluation import CheckMemo
from test_graders import FakeJudge, JourneyTask, harness, journey_case, journey_contract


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
