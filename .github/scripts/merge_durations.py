"""Merge the per-shard pytest-split durations files into one file.

Usage: merge_durations.py <dir> <out> [<coverage-dir> <shard-count>]

Read every `*.json` file in `<dir>` and write the union of their test durations to `<out>`, keys sorted.
Each collected test runs in exactly one shard, so a test id in two files is an error (exit 1).
With a coverage directory and shard count, require every CI input before merging.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import cast


def merge(directory: Path) -> dict[str, float]:
    """Return the union of the `*.json` durations files in `directory`; raise `ValueError` on bad input."""
    files = sorted(directory.glob("*.json"))
    if not files:
        raise ValueError(f"no durations files (*.json) in {directory}")
    merged: dict[str, float] = {}
    owner: dict[str, str] = {}
    for path in files:
        data = cast(object, json.loads(path.read_text()))
        if not isinstance(data, dict):
            raise ValueError(f"{path.name}: expected a JSON object of test id to seconds")
        # JSON object keys are always strings.
        for test, seconds in cast(dict[str, object], data).items():
            if isinstance(seconds, bool) or not isinstance(seconds, int | float):
                raise ValueError(f"{path.name}: {test!r} has no numeric duration")
            if test in owner:
                raise ValueError(f"{test} is in both {owner[test]} and {path.name}")
            owner[test] = path.name
            merged[test] = float(seconds)
    return dict(sorted(merged.items()))


def _require_ci_inputs(durations_dir: Path, coverage_dir: Path, shard_count: int) -> None:
    if shard_count < 1:
        raise ValueError("shard count must be positive")

    coverage_names = {path.name for path in coverage_dir.glob("*.cov") if path.is_file()}
    # Parallel coverage adds at least three dot-separated suffix components.
    coverage_names.update(
        path.name.partition(".cov.")[0] + ".cov"
        for path in coverage_dir.glob("*.cov.?*.?*.?*")
        if path.is_file()
    )
    expected_coverage = {"fromargs-pytest.cov", "agent-session-analytics-pytest.cov"}
    expected_durations: list[Path] = []
    for index in range(1, shard_count + 1):
        shard = f"{index}of{shard_count}"
        expected_coverage.add(f"wedge-pytest.{shard}.cov")
        for lane in ("skillz-pytest", "skillz-e2e-pytest"):
            stem = f"{lane}.{shard}"
            expected_coverage.add(f"{stem}.cov")
            expected_durations.extend((durations_dir / f"{stem}.json", durations_dir / f"{stem}.xml"))

    missing = [coverage_dir / name for name in sorted(expected_coverage - coverage_names)]
    missing.extend(path for path in expected_durations if not path.is_file())
    if missing:
        raise ValueError("missing CI inputs: " + ", ".join(str(path) for path in missing))


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 4):
        print("usage: merge_durations.py <dir> <out> [<coverage-dir> <shard-count>]", file=sys.stderr)
        return 2
    durations_dir = Path(argv[0])
    try:
        if len(argv) == 4:
            _require_ci_inputs(durations_dir, Path(argv[2]), int(argv[3]))
        merged = merge(durations_dir)
    except (OSError, ValueError) as error:
        print(f"merge_durations: {error}", file=sys.stderr)
        return 1
    out = Path(argv[1])
    out.parent.mkdir(parents=True, exist_ok=True)
    _ = out.write_text(json.dumps(merged, indent=4, sort_keys=True) + "\n")
    print(f"merged {len(merged)} test durations into {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
