"""Stage shipped task examples and run the real command grader."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import cast

from skillz_experiments._contract import load_contract
from skillz_experiments._seed import seed_cases

TARGET = Path(__file__).resolve().parents[4] / "skills/skillz"
PYTHON = "no-uv-binary"
CATALOG = "catalog-python"


def stage(tmp_path: Path, case_id: str, delivery: str, side: str = "pass") -> Path:
    cases = seed_cases(TARGET)
    assert cases is not None
    case = next(entry for entry in cases if entry["id"] == case_id)
    for name, text in cast(dict[str, str], case["files"]).items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(text)
    return shutil.copytree(TARGET / "evals/proofs" / delivery / side / "output", tmp_path / "output")


def grade(tmp_path: Path) -> dict[str, object]:
    grader = load_contract(TARGET).grader("task")
    assert grader.type == "hybrid"
    done = subprocess.run(grader.argv, cwd=tmp_path, capture_output=True, text=True, timeout=20, check=True)
    return cast(dict[str, object], json.loads(done.stdout))
