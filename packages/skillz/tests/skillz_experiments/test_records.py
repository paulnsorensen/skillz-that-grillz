from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest

from skillz_experiments._cases import Case, CodedError, Fixture, Journey, text_map
from skillz_experiments._records import SCHEMA_VERSION, development_key, open_record, read, share_files, write, write_bytes


@pytest.mark.usefixtures("umask_022")
def test_orphan_checkpoint_does_not_block_a_new_write(tmp_path: Path) -> None:
    record = tmp_path / "run.json"
    orphan = tmp_path / "run.tmp"
    _ = orphan.write_text("interrupted checkpoint")
    write(record, {"phase": "baseline"})
    assert read(record) == {"phase": "baseline"}
    assert record.stat().st_mode & 0o077 == 0
    assert orphan.read_text() == "interrupted checkpoint"


def test_failed_checkpoint_preserves_record_and_cleans_its_temporary(tmp_path: Path) -> None:
    record = tmp_path / "run.json"
    write(record, {"phase": "prepared"})
    before = set(tmp_path.iterdir())
    with pytest.raises(TypeError):
        write(record, {"bad": object()})
    assert read(record) == {"phase": "prepared"}
    assert set(tmp_path.iterdir()) == before
    write(record, {"phase": "baseline"})
    assert read(record) == {"phase": "baseline"}


def test_open_record_rejects_other_schema_versions_with_a_code(tmp_path: Path) -> None:
    record = tmp_path / "run.json"
    write(record, {"schema_version": SCHEMA_VERSION - 1, "phase": "baseline"})
    with pytest.raises(CodedError) as caught:
        _ = open_record(record)
    assert caught.value.code == "run-schema-old"
    write(record, {"schema_version": SCHEMA_VERSION, "phase": "prepared"})
    assert open_record(record)["phase"] == "prepared"


def test_write_bytes_leaves_the_target_and_no_temporary_when_the_guard_refuses(tmp_path: Path) -> None:
    target = tmp_path / "login.json"
    assert write_bytes(target, b"one") and target.read_bytes() == b"one" and target.stat().st_mode & 0o777 == 0o600
    assert not write_bytes(target, b"two", guard=lambda: False)
    assert target.read_bytes() == b"one" and [path.name for path in tmp_path.iterdir()] == ["login.json"]


def test_write_bytes_returns_true_when_the_directory_fsync_fails_after_the_replace(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "login.json"
    real_open = os.open

    def no_directory(path: str | Path, flags: int, *args: int) -> int:
        if flags & os.O_DIRECTORY:
            raise OSError("directory fsync unsupported")
        return real_open(path, flags, *args)

    # Undo the patch before teardown: tmp_path cleanup calls os.open with dir_fd while it removes the directory.
    with monkeypatch.context() as patch:
        patch.setattr(os, "open", no_directory)
        assert write_bytes(target, b"one")
    assert target.read_bytes() == b"one"


@pytest.mark.ac("gh-580:AC-2")
@pytest.mark.parametrize(("values", "selected"), [
    (["a"] * 12 + ["b" * 100] * 2, "b" * 100),
    (["aaaa"] * 4 + ["éé"] * 3, "éé"),
    (["a", "b", "a", "b"], "b"),
])
def test_fixture_selection_uses_saved_serialized_bytes_not_first_value_or_frequency(values: list[str], selected: str) -> None:
    for ordered in (values, list(reversed(values))):
        fixtures: dict[str, Fixture] = {}
        shared = share_files([{"files": {"input.txt": value}} for value in ordered], fixtures)
        assert fixtures == {"input.txt": selected}
        assert [text_map(case["files"], fixtures) for case in shared] == [{"input.txt": value} for value in ordered]


@pytest.mark.ac("gh-580:AC-2")
def test_later_sharing_does_not_rebind_existing_fixture_references() -> None:
    fixtures: dict[str, Fixture] = {}
    first = share_files([{"files": {"input.txt": "first"}}], fixtures)
    later = share_files([{"files": {"input.txt": "b" * 100}}] * 12, fixtures)
    assert fixtures == {"input.txt": "first"}
    assert text_map(first[0]["files"], fixtures) == {"input.txt": "first"}
    assert all(text_map(case["files"], fixtures) == {"input.txt": "b" * 100} for case in later)


def test_a_development_key_changes_with_each_scored_input_of_a_case() -> None:
    case = Case("a-0", "a", "train", "Do it.", {"input.txt": "real\n"}, {"answer": "yes"}, "skill", True, kind="task")
    same = replace(case, files=dict(case.files))
    changed = [replace(case, request="Do another."), replace(case, expected={"answer": "no"}),
               replace(case, files={"input.txt": "other\n"}), replace(case, family="b"), replace(case, split="validation"),
               replace(case, kind="rewrite"), replace(case, journey=Journey("Plan.")), replace(case, regression=True)]
    assert development_key(same) == development_key(case)
    assert len({development_key(item) for item in (case, *changed)}) == 1 + len(changed)
