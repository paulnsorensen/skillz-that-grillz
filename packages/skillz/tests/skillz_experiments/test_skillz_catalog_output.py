"""Reject malformed catalog helper output before model judgment."""
from __future__ import annotations

import pytest

from test_skillz_catalog import HELPER, grade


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
