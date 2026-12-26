"""Reject catalog helpers with incorrect counts, streams, or exit codes."""
from __future__ import annotations

from pathlib import Path

import pytest

from skillz_task_gate import CATALOG, grade, stage


@pytest.mark.parametrize(("old", "new", "failed"), [
    ('row["region"]', 'row["region"].lower()', "original catalog"),
    ('row["region"]', 'row["region"].replace("West", "North")', "changed catalog"),
    ("), sort_keys=True", ') or {"none": 0}, sort_keys=True', "header-only catalog"),
    ('Counter(row["region"] for row in rows)', '{"North": 2, "South": True}', "original catalog"),
    ('print(json.dumps(Counter', 'print("noise", file=sys.stderr); print(json.dumps(Counter', "original catalog"),
    ('print(json.dumps(Counter', 'print("{}"); print(json.dumps(Counter', "original catalog"),
    ('print(json.dumps(Counter', 'print(" " * 4097); print(json.dumps(Counter', "original catalog"),
    ("raise SystemExit(2)", "raise SystemExit(3)", "no argument"),
    ("raise SystemExit(2)", "print(); raise SystemExit(2)", "no argument"),
    ("raise SystemExit(3)", "print(file=sys.stderr); raise SystemExit(3)", "missing region"),
    ('{"error": "missing region column"}', "{}", "missing region"),
    ('{"error": "expected a catalog path"}', '"usage"', "no argument"),
])
def test_catalog_rejects_broken_results(tmp_path: Path, old: str, new: str, failed: str) -> None:
    helper = stage(tmp_path, CATALOG, CATALOG) / "evals/files/scripts/regions.py"
    source = helper.read_text()
    assert old in source
    _ = helper.write_text(source.replace(old, new))
    result = grade(tmp_path)
    assert result["score"] == 0 and failed in str(result["failed"])
