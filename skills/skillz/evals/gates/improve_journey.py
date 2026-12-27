"""Gate for the /skillz improve journeys. It prints {"score": 1, "failed": []} or {"score": 0, "failed": [...]}.

It compares the final files with the fixtures: the toy `SKILL.md` must change, and its `evals/journeys.json` must be new or changed.
The judge grades the order of the writes from the trace, because the agent can write a file with any tool.
"""
import json
import pathlib

BEFORE, AFTER = pathlib.Path("toys"), pathlib.Path("output/toys")


def text_of(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def main() -> None:
    toys = sorted(path.parent.name for path in BEFORE.glob("*/SKILL.md"))
    failed = [f"unchanged:{toy}/{name}" for toy in toys for name in ("SKILL.md", "evals/journeys.json")
              if text_of(AFTER / toy / name) in ("", text_of(BEFORE / toy / name))]
    if not toys:
        failed.append("no-toy")
    print(json.dumps({"score": 0 if failed else 1, "failed": failed}))


main()
