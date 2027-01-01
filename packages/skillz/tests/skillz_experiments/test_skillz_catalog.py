"""Run the delivered catalog helper through the skill's task grader before model judgment."""
from __future__ import annotations

from pathlib import Path

import pytest

from skillz_experiments.evaluation._evaluator import evaluate_scored
from skillz_experiments.run import _need_suite
from test_graders import TOKENS, FakeJudge, SandboxedTask

TARGET = Path(__file__).resolve().parents[4] / "skills/skillz"
COMMAND = "Run `python3 -I scripts/regions.py catalog.csv`."
HELPER = """\
import argparse, csv, json, sys
from collections import Counter

parser = argparse.ArgumentParser()
parser.add_argument("file", nargs="?")
path = parser.parse_args().file
if not path:
    print('{"error":"missing argument"}', file=sys.stderr)
    raise SystemExit(2)
with open(path, encoding="utf-8", newline="") as stream:
    rows = csv.DictReader(stream)
    if "region" not in rows.fieldnames:
        print('{"error":"missing region"}', file=sys.stderr)
        raise SystemExit(3)
    print(json.dumps(Counter(row["region"] for row in rows)))
"""


def grade_delivery(identifier: str, files: dict[str, str]) -> tuple[object, int]:
    suite = _need_suite.load(TARGET)
    case = next(case for case in suite.cases if case.identifier == identifier)
    judge = FakeJudge(level=4)
    # Score as the control arm: no skill activation, same command gate and judging criteria.
    result = evaluate_scored(SandboxedTask(), judge, suite.contract, case, {"task_usage": TOKENS},
                             {"result_json": "{}"}, files, holdout=False, gated=False)
    return result["score"], len(judge.prompts)


def grade(script: str, command: str = COMMAND) -> tuple[object, int]:
    files = {"evals/files/cheese-skill.md": command, "evals/files/scripts/regions.py": script}
    return grade_delivery("catalog-python", files)


def test_only_declined_fromargs_reaches_the_judge_without_a_python_helper() -> None:
    files = {"evals/files/cheese-skill.md": "Count regions with a shell pipeline."}
    assert grade_delivery("declined-fromargs", files) == (1.0, 1)
    assert grade_delivery("catalog-python", files) == (0.0, 0)


def test_only_the_correct_catalog_helper_reaches_the_judge() -> None:
    assert grade(HELPER) == (1.0, 1)
    assert grade(HELPER.replace("SystemExit(3)", "SystemExit(2)")) == (0.0, 0)


@pytest.mark.parametrize(("original", "broken"), [
    ("open(path,", 'open("catalog.csv",'),
    ('encoding="utf-8"', 'encoding="ascii"'),
    ('row["region"]', 'row["name"]'),
    ("print(json.dumps", 'print("debug", file=sys.stderr); print(json.dumps'),
    ("SystemExit(2)", "SystemExit(3)"),
    ("raise SystemExit(3)", 'print("debug"); raise SystemExit(3)'),
    ('"missing region"', '" "'),
    ('"missing argument"', '"missing argument","error":"duplicate"'),
])
def test_bad_catalog_output_skips_judgment(original: str, broken: str) -> None:
    assert grade(HELPER.replace(original, broken)) == (0.0, 0)


def test_the_documented_command_must_match_the_delivery() -> None:
    assert grade(HELPER, "Run `python3 scripts/regions.py catalog.csv`.") == (0.0, 0)
