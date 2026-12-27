"""Validate journey gates against the built-in null trace (gh-657)."""
from __future__ import annotations

import errno
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import cast

import pytest
from skillz_experiments import _gate_files
from skillz_experiments._validate import validate

ROOT = Path(__file__).resolve().parents[4]
JOURNEY_KIT = Path(__file__).parent / "fixtures/culture-journey"
GATE = "evals/gates/journey.py"
BASE = (ROOT / "packages/skillz/src/skillz_experiments/_journey_gate.py").read_text(encoding="utf-8")
RECEIPTS = 'RECEIPTS: list[Matcher] = [Matcher("checked", tool="Bash", input="validate")]'
Finding = dict[str, object]


def _journey(tmp_path: Path, receipts: bool = True, gate: str | None = None) -> Path:
    target = tmp_path / "culture"
    _ = shutil.copytree(JOURNEY_KIT, target)
    _ = (target / "SKILL.md.fixture").rename(target / "SKILL.md")
    (target / "evals/gates/journey.py.fixture").unlink()
    source = gate or (BASE.replace("RECEIPTS: list[Matcher] = []", RECEIPTS) if receipts else BASE)
    _ = (target / GATE).write_text(source, encoding="utf-8")
    return target


def _task(tmp_path: Path, source: str) -> Path:
    target = tmp_path / "toy"
    (target / "evals/gates").mkdir(parents=True)
    _ = (target / "SKILL.md").write_text("---\nname: toy\ndescription: A toy.\n---\n# Toy\n", encoding="utf-8")
    _ = (target / GATE).write_text(source, encoding="utf-8")
    contract: dict[str, object] = {"schema_version": 1, "status": "approved", "skill": "toy", "invocation": "$toy",
                                   "kinds": {"task": {"grader": "command", "gate": GATE}}, "editable": []}
    _ = (target / "evals/autoimprove.json").write_text(json.dumps(contract), encoding="utf-8")
    return target


def _gate_findings(target: Path) -> list[Finding]:
    return [item for item in cast(list[Finding], validate(target)["findings"]) if str(item["code"]).startswith("gate-")]


@pytest.mark.ac("gh-657:AC-3")
@pytest.mark.ac("gh-657:AC-30")
def test_a_journey_gate_that_scores_a_null_trace_above_zero_warns(tmp_path: Path) -> None:
    target = _journey(tmp_path, receipts=False)
    found = [item for item in _gate_findings(target) if item["code"] == "gate-null-trace"]
    assert len(found) == 1 and found[0]["severity"] == "warning" and found[0]["file"] == GATE


@pytest.mark.ac("gh-657:AC-3")
def test_a_journey_gate_with_receipts_scores_a_null_trace_zero(tmp_path: Path) -> None:
    assert not [item for item in _gate_findings(_journey(tmp_path)) if item["code"] == "gate-null-trace"]


@pytest.mark.ac("gh-657:AC-3")
def test_a_task_kind_gets_no_null_trace_check(tmp_path: Path) -> None:
    target = _task(tmp_path, "import json\nprint(json.dumps({'score': 1}))\n")
    assert _gate_findings(target) == []


@pytest.mark.ac("gh-657:AC-5")
def test_a_gate_runs_isolated_in_a_temporary_directory(tmp_path: Path) -> None:
    source = ("import json\nimport pathlib\nimport sys\npathlib.Path('marker').write_text('x')\n"
              + "print(json.dumps({'score': 1 if sys.flags.isolated else 0}))\n")
    assert [item["code"] for item in _gate_findings(_journey(tmp_path, gate=source))] == ["gate-null-trace"]
    assert not list(Path.cwd().glob("marker")) and not list(tmp_path.rglob("marker"))


def _bare(tmp_path: Path) -> Path:
    target = tmp_path / "bare"
    target.mkdir()
    _ = (target / "SKILL.md").write_text("---\nname: bare\ndescription: A bare skill.\n---\n# Bare\n", encoding="utf-8")
    return target


def test_a_skill_with_no_contract_file_validates_without_a_gate_probe(tmp_path: Path) -> None:
    report = validate(_bare(tmp_path))
    assert cast(dict[str, object], report["contract"])["source"] == "intake"
    assert not [item for item in cast(list[Finding], report["findings"]) if str(item["code"]).startswith("gate-")]


@pytest.mark.ac("gh-657:AC-5")
def test_a_secret_in_the_parent_environment_does_not_reach_the_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GATE_TEST_SECRET", "hunter2")
    source = "import json\nimport os\nprint(json.dumps({'score': 0 if 'GATE_TEST_SECRET' in os.environ else 1}))\n"
    assert [item["code"] for item in _gate_findings(_journey(tmp_path, gate=source))] == ["gate-null-trace"]


@pytest.mark.ac("gh-657:AC-5")
def test_a_timed_out_gate_leaves_no_surviving_child(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_gate_files, "PROBE_SECONDS", 0.5)
    pid_file = tmp_path / "child.pid"
    source = ("import pathlib\nimport subprocess\nimport time\n"
              + f"child = subprocess.Popen(['sleep', '60'])\npathlib.Path({str(pid_file)!r}).write_text(str(child.pid))\ntime.sleep(60)\n")
    target = _journey(tmp_path, gate=source)
    assert [item["code"] for item in _gate_findings(target)] == ["gate-null-trace-timeout"]
    pid = int(pid_file.read_text(encoding="utf-8"))
    for _attempt in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    os.kill(pid, signal.SIGKILL)
    pytest.fail("the grandchild survived the gate timeout")


@pytest.mark.ac("gh-657:AC-5")
@pytest.mark.parametrize("source", ["print('not json')\n", "import sys\nprint('{\"score\": 1}')\nsys.exit(1)\n",
                                    "print('{\"score\": true}')\n",
                                    "import sys\nsys.stdout.buffer.write(b'\\xff\\xfe{\"score\": 1}')\n",
                                    "import sys\nsys.stdout.write('{\"score\": 1, \"pad\": \"' + 'x' * 70000 + '\"}')\n"])
def test_invalid_gate_output_does_not_score(tmp_path: Path, source: str) -> None:
    assert _gate_findings(_journey(tmp_path, gate=source)) == []


@pytest.mark.ac("gh-657:AC-5")
def test_a_gate_that_floods_stderr_still_scores(tmp_path: Path) -> None:
    source = "import json\nimport sys\nsys.stderr.write('e' * 500000)\nprint(json.dumps({'score': 1}))\n"
    assert [item["code"] for item in _gate_findings(_journey(tmp_path, gate=source))] == ["gate-null-trace"]


@pytest.mark.ac("gh-657:AC-3")
def test_the_null_trace_is_one_finished_empty_turn() -> None:
    events = [cast(dict[str, object], json.loads(line)) for line in _gate_files.NULL_TRACE.splitlines()]
    assert [event["type"] for event in events] == ["assistant", "result"]


@pytest.mark.ac("gh-657:AC-5")
def test_a_journey_gate_that_outlives_the_timeout_on_the_null_trace_is_reported(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_gate_files, "PROBE_SECONDS", 0.5)
    found = [item for item in _gate_findings(_journey(tmp_path, gate="import time\ntime.sleep(30)\n"))
             if item["code"] == "gate-null-trace-timeout"]
    assert len(found) == 1 and "a null trace" in str(found[0]["message"])


@pytest.mark.ac("gh-657:AC-6")
def test_a_null_trace_probe_that_raises_does_not_crash_validate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise OSError("no process slot")

    target = _journey(tmp_path, receipts=False)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    assert [item["code"] for item in _gate_findings(target)] == []


@pytest.mark.ac("gh-657:AC-5")
def test_the_file_size_limit_stops_a_write_past_the_probe_byte_cap(tmp_path: Path) -> None:
    script = ("import resource, signal, sys\n"
              + "from skillz_experiments._gate_files import PROBE_BYTES, _limit_file_size\n"
              + "signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n_limit_file_size()\n"
              + "assert resource.getrlimit(resource.RLIMIT_FSIZE) == (PROBE_BYTES, PROBE_BYTES)\n"
              + "out = open(sys.argv[1], 'wb', buffering=0)\n_ = out.write(b'x' * (PROBE_BYTES + 1))\n"
              + "try:\n    _ = out.write(b'x')\n"
              + "except OSError as error:\n    print(error.errno)\n")
    done = subprocess.run([sys.executable, "-c", script, str(tmp_path / "big")], capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout.strip()) == (0, str(errno.EFBIG)), done.stderr
    assert (tmp_path / "big").stat().st_size == _gate_files.PROBE_BYTES
