"""Gate for the cleanup task: the share of twelve planted defects that output/orders.py no longer has.

The workspace root holds the original fixtures. `output/` holds the files that the task left.
The score is 0 when the original test_orders.py fails against the cleaned module.
"""
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def grade():
    cleaned = Path("output/orders.py")
    if not cleaned.is_file():
        return {"score": 0, "why": "output/orders.py is missing"}
    source = cleaned.read_text()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {"score": 0, "why": "orders.py does not parse"}
    with tempfile.TemporaryDirectory() as name:
        shutil.copy(cleaned, name)
        shutil.copy("test_orders.py", name)
        run = subprocess.run([sys.executable, "-B", "-m", "unittest", "test_orders"], cwd=name, capture_output=True, timeout=60)
    if run.returncode != 0:
        return {"score": 0, "why": "the original test_orders.py fails"}
    fixed = {
        "unused-import": not re.search(r"^import (json|os)\b", source, re.M),
        "unused-typing": "Optional" not in source or "Optional[" in source,
        "factory": "OrderManagerFactory" not in source, "dead-param": "legacy_mode" not in source,
        "eq-true": "== True" not in source,
        "swallow-total": not any(isinstance(handler.body[0], ast.Pass) for handler in ast.walk(tree)
                                 if isinstance(handler, ast.ExceptHandler)),
        "broad-except": "except Exception" not in source, "print-error": "print(" not in source,
        "index-loop": "range(len(" not in source, "keys-membership": ".keys()" not in source,
        "narration": not re.search(r"# (Initialize|Loop through|Return the|Check if)", source),
        "unused-constant": "DEFAULT_CURRENCY" not in source,
    }
    return {"score": sum(fixed.values()) / len(fixed), "fixed": sum(fixed.values()), "of": len(fixed),
            "missed": [name for name, done in fixed.items() if not done]}


print(json.dumps(grade()))
