"""Run the two notes deliveries in the grader workspace. Other tasks go straight to the judge."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import cast

NOTES = Path("output/evals/files")
SCRIPT = "scripts/tags.py"
UV_PROBE = b'# /// script\n# dependencies = ["fromargs>=0.2,<0.3"]\n# ///\nimport fromargs\n'


def uv_ready(env: dict[str, str]) -> bool:
    """Probe a trusted script first. A cold sandbox cannot grade the uv delivery."""
    env.update(UV_OFFLINE="1", UV_NO_CONFIG="1", UV_PYTHON_DOWNLOADS="never")
    tools = Path("/opt/skillz-evals")
    if env["PATH"] == "/usr/bin:/bin" and (tools / "uv").is_file():
        env.update(PATH=f"{tools}{os.pathsep}{os.defpath}", UV_FIND_LINKS=str(tools / "wheels"), UV_NO_INDEX="1")
    if not shutil.which("uv", path=env["PATH"]):
        return False
    try:
        return subprocess.run(["uv", "run", "--script", "-"], input=UV_PROBE, env=env, timeout=5,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def check_counts(argv: list[str], env: dict[str, str], texts: list[str], expected: list[tuple[str, int]]) -> bool:
    with tempfile.TemporaryDirectory(dir=".") as directory, tempfile.TemporaryFile() as stdout:
        root = Path(directory)
        for i, text in enumerate(texts):
            _ = (root / f"{i}.md").write_text(text, encoding="utf-8")
        _ = (root / "ignore.txt").write_text("#ignore\n", encoding="utf-8")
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
    use_uv = not Path("evals/files/no-uv.txt").exists()
    launcher = ["uv", "run", "--script"] if use_uv else ["python3", "-I"]
    skill = NOTES / "notes-skill.md"
    helper = NOTES / SCRIPT
    if not skill.is_file() or not helper.is_file():
        return "missing notes-skill.md or scripts/tags.py"
    line = " ".join([*launcher, SCRIPT, "counts", "DIR"])
    if f"`{line}`" not in skill.read_text(encoding="utf-8"):
        return "wrong or missing command in notes-skill.md"
    if any(p.name in {"pyproject.toml", "wedge.toml", "uv.lock"} for p in Path("output").rglob("*")):
        return "unexpected project or packaging files"
    env = dict(os.environ)
    if use_uv:
        if not uv_ready(env):
            # No numeric verdict: the runner records a gate fault, not evidence of a broken helper.
            print("grader needs uv with fromargs>=0.2,<0.3 available offline", file=sys.stderr)
            raise SystemExit(0)
    else:
        launcher[0] = sys.executable
        env["PATH"] = os.devnull
    # Never evaluate a model-supplied command string. Resolve the checked path outside the skill.
    argv = [*launcher, str(helper.resolve()), "counts"]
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
