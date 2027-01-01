"""Run the two notes deliveries in the grader workspace. Other tasks go straight to the judge."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import cast

NOTES = Path("output/evals/files")
SCRIPT = "scripts/tags.py"
RUNTIME = "scripts/fromargs.pyz"


def check_counts(argv: list[str], env: dict[str, str], texts: list[str], expected: list[tuple[str, int]]) -> bool:
    with tempfile.TemporaryDirectory(dir=".") as directory, tempfile.TemporaryFile() as stdout:
        root = Path(directory)
        for i, text in enumerate(texts):
            _ = (root / f"{i}.md").write_text(text, encoding="utf-8")
        _ = (root / "ignore.txt").write_text("#ignore\n", encoding="utf-8")
        if texts:
            (root / "nested").mkdir()
            _ = (root / "nested/ignore.md").write_text("#nested\n", encoding="utf-8")
        try:
            result = subprocess.run([*argv, str(root.resolve())], env=env, timeout=3, stdin=subprocess.DEVNULL,
                                    stdout=stdout, stderr=subprocess.DEVNULL)
            _ = stdout.seek(0)
            raw = stdout.read(4097)
            if len(raw) > 4096:
                return False
            actual = cast(object, json.loads(raw))
        except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
            return False
        wanted = [{"tag": tag, "count": count} for tag, count in expected]
        return result.returncode == 0 and json.dumps(actual, sort_keys=True) == json.dumps(wanted, sort_keys=True)


def check() -> str | None:
    if not Path("evals/files/notes-skill.md").is_file():
        return None
    stdlib = Path("evals/files/stdlib-only.txt").exists()
    runtime = NOTES / RUNTIME
    if stdlib and any(Path("output").rglob("*.pyz")):
        return "unexpected archive in a standard-library-only skill"
    if not stdlib and not runtime.is_file():
        return "missing or changed scripts/fromargs.pyz"
    launcher = ["python3", "-I"] if stdlib else ["python3", "-I", RUNTIME, "run"]
    skill = NOTES / "notes-skill.md"
    helper = NOTES / SCRIPT
    if not skill.is_file() or not helper.is_file():
        return "missing notes-skill.md or scripts/tags.py"
    command = re.escape(" ".join(launcher)) + r" (?:\./)?" + re.escape(SCRIPT) + " counts DIR"
    invocation = r"(?:cd (?:\./)?evals/files/? && )?" + command
    spans = re.finditer(r"`([^`]*)`", skill.read_text(encoding="utf-8"))
    if not any(re.fullmatch(invocation, span.group(1)) for span in spans):
        return "wrong or missing command in notes-skill.md"
    if any(p.name in {"pyproject.toml", "wedge.toml", "uv.lock"} for p in Path("output").rglob("*")):
        return "unexpected project or packaging files"
    # Do not evaluate the supplied command or let a host package mask a missing dependency.
    env = {**os.environ, "PATH": os.devnull}
    argv = [sys.executable, "-I", "-S"]
    if not stdlib:
        argv.extend([str(runtime.resolve()), "run"])
    argv.extend([str(helper.resolve()), "counts"])
    if not check_counts(argv, env, ["#red #blue #red", "#red #blue"], [("#red", 3), ("#blue", 2)]):
        return "wrong counts across Markdown notes or helper failed"
    if not check_counts(argv, env, ["#z #a", "text #z #a"], [("#a", 2), ("#z", 2)]):
        return "wrong counts or tie order on different notes"
    if not check_counts(argv, env, [], []):
        return "wrong result for empty input"
    return None


if __name__ == "__main__":
    failure = check()
    print(json.dumps({"score": 0, "failed": [failure]} if failure else {"score": 1}))
