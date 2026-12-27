"""Gate for the /skillz improve journeys. It prints {"score": 1, "failed": []} or {"score": 0, "failed": [...]}.

It checks two hard rules for each toy skill:
1. The final `SKILL.md` differs from its fixture, and so does `evals/journeys.json`.
2. Every write under `evals/` ends before the first write of `SKILL.md` starts. Overlapping calls fail.
The gate reads the write calls from trace/events.jsonl. It knows the edit tools, Codex file changes, and common shell writes.
A failed edit wrote nothing, so it does not count. A failed shell call counts, because it can write before it fails.
The judge decides the order when one call writes both files, or when the gate does not recognize a write.
"""
import json
import pathlib
import re
import shlex
from typing import cast

BEFORE, AFTER = pathlib.Path("toys"), pathlib.Path("output/toys")
EDITS = {"Write", "Edit", "MultiEdit"}
# The words of one shell command. A quoted `;` or `|` does not end the command.
WORDS = r"""(?:'[^']*'|"(?:[^"\\]|\\[\s\S])*"|\\[\s\S]|[^\n;&|'"\\])*"""


def mapping(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


def items(value: object) -> list[dict[str, object]]:
    return [mapping(item) for item in cast(list[object], value)] if isinstance(value, list) else []


def script_of(command: str) -> str:
    """Return SCRIPT for the Codex form `/bin/zsh -lc SCRIPT`, else the command."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    return words[2] if len(words) == 3 and words[1] in ("-c", "-lc") else command


def calls() -> list[tuple[int, int, str]]:
    """Return the start line, the end line, and the shell text of each call. An edit of PATH reads as `> PATH`."""
    starts: dict[str, int] = {}
    ends: dict[str, int] = {}
    texts: dict[str, str] = {}
    edits: set[str] = set()
    lines = pathlib.Path("trace/events.jsonl").read_text(encoding="utf-8").splitlines()
    for place, line in enumerate(lines):
        event = mapping(cast(object, json.loads(line)))
        for block in items(mapping(event.get("message")).get("content")):
            if block.get("type") == "tool_use":
                key, data = str(block.get("id")), mapping(block.get("input"))
                starts[key] = place
                texts[key] = f"> {data.get('file_path')}" if block.get("name") in EDITS else str(data.get("command", ""))
                if block.get("name") in EDITS:
                    edits.add(key)
            elif block.get("type") == "tool_result":
                key = str(block.get("tool_use_id"))
                ends[key] = place
                if key in edits and block.get("is_error") is True:
                    texts[key] = ""
        item = mapping(mapping(event.get("params")).get("item"))
        if item.get("type") in ("commandExecution", "fileChange"):
            key = str(item.get("id"))
            _ = starts.setdefault(key, place)
            if event.get("method") == "item/completed":
                ends[key] = place
                applied = item.get("type") == "fileChange" and item.get("status", "completed") == "completed"
                changes = [f"> {change.get('path')}" for change in items(item.get("changes")) if applied]
                texts[key] = "\n".join([script_of(str(item.get("command", ""))), *changes])
    return [(start, ends.get(key, len(lines)), texts.get(key, "")) for key, start in starts.items()]


def writes(text: str, toy: str, name: str) -> bool:
    path = rf"['\"]?(?:[^\s'\"]*toys/{re.escape(toy)}/|\./)?{name}['\"]?(?=$|[\s;&|()<>,])"
    return re.search(rf"(?<![-=])>\s*{path}|\btee\s+(?:-a\s+)?{path}|\bsed\s+-i{WORDS}\s{path}"
                     + rf"|\b(?:cp|mv)\s[^\n;&|]*\s{path}\s*(?:$|[\n;&|])|{path}\)\.write_text|open\({path},\s*['\"][wax]", text) is not None


def text_of(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def main() -> None:
    toys = sorted(path.parent.name for path in BEFORE.glob("*/SKILL.md"))
    failed = [f"unchanged:{toy}/{name}" for toy in toys for name in ("SKILL.md", "evals/journeys.json")
              if text_of(AFTER / toy / name) in ("", text_of(BEFORE / toy / name))]
    if not toys:
        failed.append("no-toy")
    for toy in toys:
        skill, evals = ([call for call in calls() if writes(call[2], toy, name)] for name in (r"SKILL\.md", r"evals/[^\s'\"]+"))
        if skill and any(call[1] >= min(skill)[0] for call in evals if call != min(skill)):
            failed.append(f"evals-after-skill:{toy}")
    print(json.dumps({"score": 0 if failed else 1, "failed": failed}))


main()
