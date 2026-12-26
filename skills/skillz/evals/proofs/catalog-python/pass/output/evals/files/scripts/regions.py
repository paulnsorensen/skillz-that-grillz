import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import cast

parser = argparse.ArgumentParser()
_ = parser.add_argument("catalog", type=Path, nargs="?")
catalog = cast(Path | None, vars(parser.parse_args())["catalog"])
if catalog is None:
    print(json.dumps({"error": "expected a catalog path"}), file=sys.stderr)
    raise SystemExit(2)
with catalog.open(encoding="utf-8", newline="") as source:
    rows = csv.DictReader(source)
    if "region" not in (rows.fieldnames or []):
        print(json.dumps({"error": "missing region column"}), file=sys.stderr)
        raise SystemExit(3)
    print(json.dumps(Counter(row["region"] for row in rows), sort_keys=True))
