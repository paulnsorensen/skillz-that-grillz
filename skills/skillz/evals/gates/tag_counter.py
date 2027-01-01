"""Check the delivered notes and catalog helpers before judging the response."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import cast

SKILL_DIR = Path("output/evals/files")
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


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate JSON field")
    return fields


def _catalog_probe(filename: str, expected: dict[str, int] | int) -> str | None:
    argv = [sys.executable, "-I", "scripts/regions.py"]
    if filename:
        argv.append(filename)
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        done = subprocess.run(argv, cwd=SKILL_DIR, env={**os.environ, "PATH": os.devnull}, timeout=3,
                              stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr)
        status = expected if isinstance(expected, int) else 0
        if done.returncode != status:
            return f"expected exit {status}, got {done.returncode}"
        _ = stdout.seek(0)
        _ = stderr.seek(0)
        out, err = stdout.read(4097), stderr.read(4097)
    if len(out) > 4096 or len(err) > 4096:
        return "output exceeds 4096 bytes"
    if status and (out or len(err.splitlines()) != 1):
        return "expected empty stdout and one error line on stderr"
    if not status and err:
        return "expected empty stderr"
    raw = err if status else out
    actual = cast(object, json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields))
    # JSON booleans and floats are not integer counts, even when Python considers them equal.
    encoded = json.dumps(actual, sort_keys=True, allow_nan=False)
    if not status:
        return None if encoded == json.dumps(expected, sort_keys=True) else "wrong counts"
    message = cast(dict[str, object], actual).get("error") if isinstance(actual, dict) else None
    return None if isinstance(message, str) and message.strip() else "expected a JSON error object"


def check_catalog(catalog: Path) -> str | None:
    skill = SKILL_DIR / "cheese-skill.md"
    if not skill.is_file() or not (SKILL_DIR / "scripts/regions.py").is_file():
        return "missing cheese-skill.md or scripts/regions.py"
    spans = re.findall(r"`([^`]*)`", skill.read_text(encoding="utf-8"))
    if "python3 -I scripts/regions.py catalog.csv" not in spans:
        return "wrong or missing command in cheese-skill.md"
    probes: dict[str, dict[str, int] | int] = {
        "catalog.csv": {"North": 2, "South": 1},
        "changed.csv": {"Québec": 1, "West": 3},
        "empty.csv": {},
        "": 2,
        "missing-region.csv": 3,
    }
    try:
        _ = shutil.copyfile(catalog, SKILL_DIR / "catalog.csv")
        changed = 'name,region\n"Brie, aged",West\nGouda,Québec\nEdam,West\nFeta,West\n'
        _ = (SKILL_DIR / "changed.csv").write_text(changed, encoding="utf-8")
        _ = (SKILL_DIR / "empty.csv").write_text("name,region\n", encoding="utf-8")
        _ = (SKILL_DIR / "missing-region.csv").write_text("name\nBrie\n", encoding="utf-8")
        for filename, expected in probes.items():
            if failure := _catalog_probe(filename, expected):
                return f"{filename or 'no argument'}: {failure}"
    except (OSError, ValueError, RecursionError, subprocess.TimeoutExpired):
        return "catalog helper failed or returned invalid JSON"
    return None


def check() -> str | None:
    catalog = Path("evals/files/catalog.csv")
    if not catalog.is_file() and not Path("evals/files/notes-skill.md").is_file():
        return None
    if any(p.name in {"pyproject.toml", "wedge.toml", "uv.lock"} for p in Path("output").rglob("*")):
        return "unexpected project or packaging files"
    if catalog.is_file():
        return check_catalog(catalog)
    use_uv = not Path("evals/files/no-uv.txt").exists()
    launcher = ["uv", "run", "--script"] if use_uv else ["python3", "-I"]
    skill = SKILL_DIR / "notes-skill.md"
    helper = SKILL_DIR / SCRIPT
    if not skill.is_file() or not helper.is_file():
        return "missing notes-skill.md or scripts/tags.py"
    command = re.escape(" ".join(launcher)) + r" (?:\./)?" + re.escape(SCRIPT) + " counts DIR"
    invocation = r"(?:cd (?:\./)?evals/files/? && )?" + command
    spans = re.finditer(r"`([^`]*)`", skill.read_text(encoding="utf-8"))
    if not any(re.fullmatch(invocation, span.group(1)) for span in spans):
        return "wrong or missing command in notes-skill.md"
    env = dict(os.environ)
    if use_uv:
        if not uv_ready(env):
            # Only the trusted probe can signal a setup failure. Never forward a helper's exit code or output.
            print("skillz:grader-setup-failed")
            print("grader needs uv with fromargs>=0.2,<0.3 available offline", file=sys.stderr)
            raise SystemExit(75)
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
