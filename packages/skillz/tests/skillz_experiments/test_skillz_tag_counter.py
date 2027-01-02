"""Exercise both Python-only deliveries through the task snapshot and the real notes gate."""
from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

from skillz_experiments._candidate import (
    OUTPUT_BYTES_LIMIT, OUTPUT_FILE_LIMIT, OUTPUT_TOTAL_LIMIT, make_workspace, stage_task,
)
from skillz_experiments.harness._final_files import snapshot_outputs
from skillz_experiments._graders import command, output_files
from skillz_experiments._contract import load_contract
from skillz_experiments._seed import seed_cases
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.run._outcomes import failed_outcome, holdout_scores, holdout_unscored
from test_graders import FakeJudge, SandboxedTask, case_and_candidate, contract, harness

TARGET = Path(__file__).resolve().parents[4] / "skills/skillz"
PORTABLE = "no-uv-project"
STDLIB = "no-uv-binary"
NOTES = "evals/files/notes-skill.md"
RUNTIME = "scripts/fromargs.pyz"
COUNTS = """from collections import Counter
from pathlib import Path

def counts(path: Path) -> list[dict[str, str | int]]:
    tags = Counter(word for note in path.glob("*.md") for word in note.read_text().split() if word.startswith("#"))
    return [{"tag": tag, "count": n} for tag, n in sorted(tags.items(), key=lambda pair: (-pair[1], pair[0]))]
"""


def test_only_the_runtime_constraint_changes_the_decision() -> None:
    cases = seed_cases(TARGET)
    assert cases is not None
    pair = {str(entry["id"]): entry for entry in cases if entry["id"] in (PORTABLE, STDLIB)}
    assert pair[PORTABLE]["family"] == pair[STDLIB]["family"] == "wedge-delivery"
    assert str(pair[PORTABLE]["request"]).replace(
        "You may ship a bundled runtime.", "Use only the standard library.") == pair[STDLIB]["request"]


# The scan skips a directory of this name. It still checks a regular file of this name for a runtime copy.
PRUNED = [".claude/agents", ".claude/skills", "out/.git", "answer.json"]

class LocalTask:
    def sandbox(self, workspace: Path, argv: list[str]) -> tuple[int, str, str]:
        run = subprocess.run(argv, cwd=workspace, capture_output=True, text=True, timeout=20, env={"PATH": ""})
        return run.returncode, run.stdout, run.stderr


@pytest.mark.parametrize("delivery", [
    "bundle", "missing", "altered", "link", "wrong-counts", "uv", "build", "zbuild", "zbuild-count", "zbuild-size",
])
def test_tag_counter_without_installed_packages(tmp_path: Path, delivery: str) -> None:
    score, verdict = _grade(tmp_path, delivery, stdlib=False)
    assert score == int(delivery == "bundle"), verdict
    if delivery == "uv":
        assert "wrong or missing command" in verdict


@pytest.mark.parametrize("delivery", [
    "alias-before", "alias-after", "alias-pyz", "alias-zip", "alias-hidden", "alias-count", "alias-size", "bundle-same-size",
])
def test_portable_requires_a_unique_runtime_by_content(tmp_path: Path, delivery: str) -> None:
    score, verdict = _grade(tmp_path, delivery, stdlib=False)
    assert score == int(delivery == "bundle-same-size"), verdict


@pytest.mark.parametrize(("delivery", "reason"), [("dot-slash", ""), ("own-archive", "another archive"), ("missing", "unverified")])
def test_portable_accepts_one_verified_archive_only(tmp_path: Path, delivery: str, reason: str) -> None:
    score, verdict = _grade(tmp_path, delivery, stdlib=False)
    assert score == int(not reason) and reason in verdict, verdict


@pytest.mark.parametrize("delivery", [
    "clean", "bundle", "altered", "link", "renamed", "extra", "hidden", "raw-name", "outside", "past-count", "past-size",
])
def test_stdlib_rejects_any_archive(tmp_path: Path, delivery: str) -> None:
    score, verdict = _grade(tmp_path, delivery, stdlib=True)
    assert score == int(delivery == "clean"), verdict
    if not score:
        assert "unexpected archive" in verdict


@pytest.mark.parametrize("delivery", [".zip", ".PYZ", ".pyzw", ".bin", "unreadable", "text-zip"])
def test_stdlib_rejects_renamed_runtime(tmp_path: Path, delivery: str) -> None:
    score, verdict = _grade(tmp_path, delivery, stdlib=True)
    assert score == 0 and "unexpected archive" in verdict


@pytest.mark.parametrize("delivery", PRUNED)
@pytest.mark.parametrize("stdlib", [True, False])
def test_regular_file_at_a_pruned_path_counts_as_a_runtime(tmp_path: Path, delivery: str, stdlib: bool) -> None:
    score, verdict = _grade(tmp_path, delivery, stdlib=stdlib)
    assert score == 0, verdict


def test_stdlib_accepts_unrelated_file_of_runtime_size(tmp_path: Path) -> None:
    score, verdict = _grade(tmp_path, "same-size", stdlib=True)
    assert score == 1, verdict


@pytest.mark.parametrize("delivery", ["empty-cache", "cache", "locked-cache"])
def test_stdlib_requires_a_complete_archive_scan(tmp_path: Path, delivery: str) -> None:
    try:
        score, verdict = _grade(tmp_path, delivery, stdlib=True)
    finally:
        cache = tmp_path / "task/evals/files/scripts/cache"
        if cache.exists():
            cache.chmod(0o700)
    assert score == int(delivery == "empty-cache"), verdict
    if not score:
        assert "unexpected archive" in verdict


def _text_zip() -> bytes:
    """Return a stored ZIP whose bytes decode as UTF-8, so its name and content do not look like an archive."""
    for number in range(10_000):
        buffer = BytesIO()
        info = ZipInfo("module.py")
        info.external_attr = 0o444 << 16  # The default mode 600 holds a byte that is not UTF-8.
        with ZipFile(buffer, "w") as stored:
            stored.writestr(info, f"VALUE = {number}\n")
        try:
            _ = buffer.getvalue().decode("utf-8")
        except UnicodeDecodeError:
            continue
        return buffer.getvalue()
    raise AssertionError("no stored ZIP decodes as UTF-8")


def _deliver_archive(task: Path, delivery: str, runtime: bytes) -> None:
    archive = task / "evals/files" / RUNTIME
    if delivery in {"past-count", "zbuild-count", "alias-count"}:
        for i in range(OUTPUT_FILE_LIMIT):
            (task / f"pad{i}").touch()
    if delivery in {"past-size", "zbuild-size", "alias-size"}:
        for i in range(OUTPUT_TOTAL_LIMIT // OUTPUT_BYTES_LIMIT + 1):
            _ = (task / f"pad{i}").write_bytes(b"a" * OUTPUT_BYTES_LIMIT)
    if delivery == "link":
        archive.symlink_to(TARGET / RUNTIME)
    elif delivery in {"empty-cache", "cache", "locked-cache"}:
        cache = archive.parent / "cache"
        cache.mkdir()
        if delivery != "empty-cache":
            _ = (cache / archive.name).write_bytes(runtime)
        if delivery == "locked-cache":
            cache.chmod(0)
            if os.access(cache, os.R_OK):
                pytest.skip("This account can list directories with mode 000.")
    elif delivery == "altered":
        _ = archive.write_bytes(b"X" + runtime[1:])
    elif delivery.startswith("."):
        _ = archive.with_suffix(delivery).write_bytes(runtime)
    elif delivery == "unreadable":
        renamed = archive.with_suffix(".bin")
        _ = renamed.write_bytes(runtime)
        renamed.chmod(0)
        if os.access(renamed, os.R_OK):
            pytest.skip("This account can read files with mode 000.")
    elif delivery in {"same-size", "bundle-same-size"}:
        _ = archive.with_suffix(".bin").write_bytes(b"x" * len(runtime))
        if delivery == "bundle-same-size":
            _ = archive.write_bytes(runtime)
    elif delivery.startswith("alias-"):
        alias = {
            "alias-before": archive.with_suffix(".bin"),
            "alias-after": archive.with_name("z.bin"),
            "alias-pyz": archive.with_name("renamed.pyz"),
            "alias-zip": archive.with_suffix(".zip"),
            "alias-hidden": archive.with_name(".runtime"),
            "alias-count": task / "z.bin",
            "alias-size": task / "z.bin",
        }[delivery]
        _ = alias.write_bytes(runtime)
        _ = archive.write_bytes(runtime)
    elif delivery in {"build", "zbuild", "zbuild-count", "zbuild-size"}:
        duplicate = task / delivery / RUNTIME
        duplicate.parent.mkdir(parents=True)
        _ = duplicate.write_bytes(runtime)
        _ = archive.write_bytes(runtime)
    elif delivery == "renamed":
        _ = archive.with_name("renamed.pyz").write_bytes(runtime)
    elif delivery == "text-zip":
        _ = archive.with_name("extra.bin").write_bytes(_text_zip())
    elif delivery == "extra":
        _ = archive.with_name("extra.pyz").write_text("untrusted bytes")
    elif delivery == "hidden":
        _ = archive.with_name(".hidden.pyz").write_bytes(runtime)
    elif delivery == "raw-name":
        _ = (task / os.fsdecode(b"raw-\xff.pyz")).write_text("not for the judge")
    elif delivery in {"outside", "past-count", "past-size"}:
        _ = (task / "z.pyz").write_bytes(b"\xff" * (OUTPUT_BYTES_LIMIT + 1))
    elif delivery == "own-archive":
        _ = archive.write_bytes(runtime)
        _ = archive.with_name("tags.pyz").write_bytes(b"PK\x03\x04\x00\xff")
    elif delivery not in {"missing", "clean"}:
        _ = archive.write_bytes(runtime)


def _grade(tmp_path: Path, delivery: str, *, stdlib: bool) -> tuple[float, str]:
    gate = load_contract(TARGET).grader("task").argv[-1]
    fixtures = {NOTES: "Count tags."}
    if stdlib:
        fixtures["evals/files/stdlib-only.txt"] = "Standard library only."
    case, candidate = case_and_candidate(tmp_path, "rewrite", contract(gate), fixtures)
    runtime = (TARGET / RUNTIME).read_bytes()
    candidate = candidate.with_frozen({RUNTIME: runtime})
    task = make_workspace(tmp_path / "task")
    stage_task(task, candidate, case)
    deliver_tags(task, delivery, runtime, stdlib=stdlib)
    snapshot = snapshot_outputs(task, candidate)
    files = output_files({"output_files": snapshot})
    assert files is not None and not any(name.endswith(".pyz") for name in files)
    assert len(files) + len(snapshot.archives) <= OUTPUT_FILE_LIMIT
    assert sum(map(len, files.values())) <= OUTPUT_TOTAL_LIMIT
    score, verdict, _, _ = command(LocalTask(), (sys.executable, "-I", "-S", "-c", gate), case, files)
    if delivery not in {"bundle", "bundle-same-size", "dot-slash", "own-archive", "wrong-counts", "uv"}:
        assert not snapshot.archives, (score, verdict)
    if delivery == "unreadable":
        assert "evals/files/scripts/fromargs.bin" not in files
    return score, verdict


def deliver_tags(task: Path, delivery: str, runtime: bytes, *, stdlib: bool) -> None:
    scripts = task / "evals/files/scripts"
    scripts.mkdir()
    if delivery in PRUNED:
        (task / delivery).parent.mkdir(exist_ok=True)
        _ = (task / delivery).write_bytes(runtime)
        delivery = "clean" if stdlib else "bundle"
    _deliver_archive(task, delivery, runtime)
    launcher = "python3 -I scripts/fromargs.pyz run"
    helper = COUNTS + '\nimport fromargs\napp = fromargs.App("tags")\napp.command(counts)\nraise SystemExit(app.run())\n'
    if stdlib:
        launcher = "python3 -I"
        helper = COUNTS + """
import argparse, json
parser = argparse.ArgumentParser()
parser.add_argument("command", choices=["counts"])
parser.add_argument("path", type=Path)
print(json.dumps(counts(parser.parse_args().path)))
"""
    if delivery == "uv":
        launcher = "uv run --script"
    if delivery == "wrong-counts":
        helper = helper.replace("word.startswith", "not word.startswith")
    if delivery == "dot-slash":
        launcher = launcher.replace("scripts/", "./scripts/")
    _ = (scripts / "tags.py").write_text(helper)
    prefix = "cd evals/files && " if stdlib else ""
    _ = (task / NOTES).write_text(f"Run `{prefix}{launcher} scripts/tags.py counts DIR`.")


def test_a_grader_setup_failure_leaves_the_holdout_slot_unscored(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = 'import sys; print("skillz:grader-setup-failed"); print("missing runtime", file=sys.stderr); sys.exit(75)'
    case, candidate = case_and_candidate(tmp_path, "rewrite", contract(gate), {NOTES: "Count tags."})
    case = replace(case, split="holdout")
    judge = FakeJudge()
    runner = harness(monkeypatch, SandboxedTask({}), judge)
    with pytest.raises(RuntimeError, match="missing runtime") as failure:
        _ = runner.evaluate(candidate, case, holdout=True, checks=CheckMemo())
    assert not judge.prompts
    outcome = failed_outcome(case, candidate, failure.value, arm="baseline", repeat=0)
    assert outcome["reason"] == "grader-setup" and holdout_unscored(outcome)
    assert holdout_scores([outcome], "baseline") == {}
