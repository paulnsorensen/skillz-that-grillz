"""Gate for the /skillz improve journeys. It prints {"score": 1, "failed": []} or {"score": 0, "failed": [...]}.

For each toy skill, the final `SKILL.md` and the final `evals/journeys.json` must differ from their fixtures.
The judge decides the order of the writes from the trace. Shell text does not prove which file a command writes.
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