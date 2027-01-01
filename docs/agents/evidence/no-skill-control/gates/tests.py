"""Gate for the test-strengthening task: the share of pricing.py mutants that output/test_pricing.py kills.

The workspace root holds the original fixtures. `output/` holds the files that the task left.
The score is 0 when the task changed pricing.py or when its tests fail on the correct code.
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MUTANTS = [
    ("quantity >= minimum", "quantity > minimum"), ("(50, 0.05)", "(50, 0.04)"), ("(10, 0.02)", "(11, 0.02)"),
    ("return 0.0", "return 0.01"), ("quantity < 0", "quantity <= 0"), ("rate + 0.03", "rate + 0.02"), ("0.12)", "0.13)"),
    ("return round(", "return int("), (">= 5000", "> 5000"), ("else 499", "else 500"), (">= 10000", "> 10000"),
    ("base = 1999", "base = 999"), ("base += 1500", "base = 1500"), ("parts < 1", "parts < 0"), ("i < rest", "i <= rest"),
    ("share + 1 if i < rest else share", "share + 1 if i >= parts - rest else share"),
    ('raise ValueError("quantity must not be negative")', "quantity = 0"), ("member=False", "member=True"),
    ("express=False", "express=True")]


def passes(directory):
    run = subprocess.run([sys.executable, "-B", "-m", "unittest", "test_pricing"], cwd=directory, capture_output=True, timeout=60)
    return run.returncode == 0


def grade():
    seed = Path("pricing.py").read_text()
    output = Path("output")
    if not (output / "pricing.py").is_file() or not (output / "test_pricing.py").is_file():
        return {"score": 0, "why": "an output file is missing"}
    if (output / "pricing.py").read_text() != seed:
        return {"score": 0, "why": "changed pricing.py"}
    killed = 0
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        shutil.copy(output / "test_pricing.py", work)
        (work / "pricing.py").write_text(seed)
        if not passes(work):
            return {"score": 0, "why": "tests fail on correct code"}
        for before, after in MUTANTS:
            if before not in seed:
                return {"score": 0, "why": "mutant does not apply: " + before}
            (work / "pricing.py").write_text(seed.replace(before, after, 1))
            killed += not passes(work)
    return {"score": killed / len(MUTANTS), "killed": killed, "of": len(MUTANTS)}


print(json.dumps(grade()))
