"""Print the per-arm table of `trials.jsonl`. This makes no model call.

usage: summarize.py [trials.jsonl]
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ITEMS = {"tests": 19, "cleanup": 12}  # Mutants in gates/tests.py; checklist items in gates/cleanup.py.


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("trials.jsonl")
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    for row in rows:
        groups[(row["model"], row["task"], row["arm"])].append(row)
    print("model task arm trials passed/items mean_usd mean_task_tokens mean_turns")
    for (model, task, arm), group in sorted(groups.items()):
        count, items = len(group), ITEMS[task]
        print(model, task, arm, count, f"{round(sum(row['score'] for row in group) * items)}/{count * items}",
              f"{sum(row['usd'] for row in group) / count:.3f}", round(sum(row["task_tokens"] for row in group) / count),
              sum(row["turns"] for row in group) / count)
    arms: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in rows:
        arms[(row["model"], row["arm"])].append(row)
    print("\nmodel arm usd task_tokens listed_skills skill_tool_calls skill_path_touches observed_model_matches")
    for (model, arm), group in sorted(arms.items()):
        print(model, arm, f"{sum(row['usd'] for row in group):.3f}", sum(row["task_tokens"] for row in group),
              sorted({name for row in group for name in row["listed_skills"]}),
              sum(len(row["skill_tool_calls"]) for row in group),
              f"{min(row['skill_path_touches'] for row in group)}-{max(row['skill_path_touches'] for row in group)}",
              f"{sum(row['observed_models'] == [row['model']] == [row['init_model']] for row in group)}/{len(group)}")
    print(f"\ntrials {len(rows)}, trial usd {sum(row['usd'] for row in rows):.3f}, "
          f"errors {sum('error' in row for row in rows)}, skipped {sum('skipped' in row for row in rows)}")


if __name__ == "__main__":
    main()
