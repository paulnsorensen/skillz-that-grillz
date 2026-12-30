"""The runner keeps the record of `need` in `evals/need.json` of the skill, and it keeps what a person owns."""
from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
from threading import Event, Thread
from typing import cast

import pytest

from _need_skill import FakeNeed, entry, tree_digest, write_json, write_skill
from claude_need import need
from skillz_experiments._cases import CodedError
from skillz_experiments._records import write_bytes
from skillz_experiments.run import Stop, _need_keep
from skillz_experiments.run._need_suite import FILE_LIMIT

MODEL = "claude-test-model"
DECISION = {"choice": "keep", "reason": "The report format matters.", "revisit": "On the next model."}


def measured(target: Path, out: Path, fake: FakeNeed | None = None, model: str = MODEL,
             **arguments: object) -> dict[str, object]:
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, model, factory=FakeNeed().open, **arguments)  # pyright: ignore[reportArgumentType]
    data = stopped.value.data
    return need(target, out, model, live=True, factory=(fake or FakeNeed()).open,
                approve_cases=cast(str, data["suite_hash"]),
                approve_budget=cast(dict[str, int], data["estimate"])["calls"],
                **arguments)  # pyright: ignore[reportArgumentType]


def records_file(target: Path) -> Path:
    return target / "evals/need.json"


def document(target: Path) -> dict[str, object]:
    return cast(dict[str, object], json.loads(records_file(target).read_text()))


def records(target: Path) -> list[dict[str, object]]:
    return cast(list[dict[str, object]], document(target)["records"])


def record_of(result: dict[str, object]) -> dict[str, object]:
    return cast(dict[str, object], result["record"])


@pytest.mark.ac("gh-933:AC-23")
def test_the_first_stop_gives_the_input_hash_of_a_case_that_needs_a_control_prompt(tmp_path: Path) -> None:
    target = write_skill(tmp_path, [entry("c1", "Run /skillz on this."), entry("c2")])

    with pytest.raises(Stop) as stopped:
        _ = need(target, tmp_path / "run", MODEL, factory=FakeNeed().open)

    skipped = cast(list[dict[str, str]], stopped.value.data["skipped"])
    assert [(row["case_id"], row["reason"]) for row in skipped] == [("c1", "not-applicable")]
    assert len(skipped[0]["input_hash"]) == 64


@pytest.mark.ac("gh-933:AC-24")
def test_a_first_keep_creates_the_file_with_the_one_record(tmp_path: Path) -> None:
    target = write_skill(tmp_path)

    result = measured(target, tmp_path / "run", keep=True)

    assert result["kept"] == str(records_file(target))
    assert document(target) == {"version": 1, "records": [record_of(result)]}


@pytest.mark.ac("gh-933:AC-24")
def test_a_keep_replaces_only_the_record_of_the_same_harness_and_model(tmp_path: Path) -> None:
    target = write_skill(tmp_path)
    first = record_of(measured(target, tmp_path / "first", keep=True))
    other_model = first | {"requested_model": "claude-other-model"}
    other_harness = first | {"harness": "codex"}
    old = first | {"date": "2026-01-01T00:00:00Z"}
    write_json(records_file(target), {"version": 1, "records": [other_model, old, other_harness]})

    second = record_of(measured(target, tmp_path / "second", keep=True))

    assert second["observed_model"] is None and second["date"] != old["date"]  # Keyed by the requested model.
    assert records(target) == [other_model, second, other_harness]


@pytest.mark.ac("gh-933:AC-24")
def test_a_keep_preserves_both_case_sets_and_replaces_an_equal_set_in_any_order(tmp_path: Path) -> None:
    cases = [entry(f"c{index:02d}") for index in range(25, 0, -1)]
    excluded = entry("skipped", "Run /skillz on this.")
    target = write_skill(tmp_path, [*cases, excluded])
    evals = target / "evals/evals.json"
    write_json(evals, {"skill_name": "skillz", "evals": [*cases[:4], excluded]})
    short = record_of(measured(target, tmp_path / "short", keep=True))

    write_json(evals, {"skill_name": "skillz", "evals": [*cases, excluded]})
    full = record_of(measured(target, tmp_path / "full", keep=True))
    assert records(target) == [short, full]
    assert short["case_ids"] == ["c22", "c23", "c24", "c25"]
    full_ids = [f"c{index:02d}" for index in range(1, 26)]
    assert full["case_ids"] == full_ids

    reversed_full = full | {"case_ids": full_ids[::-1]}
    write_json(records_file(target), {"version": 1, "records": [short, reversed_full]})
    rerun = record_of(measured(target, tmp_path / "rerun", keep=True))

    assert records(target) == [short, rerun]


@pytest.mark.ac("gh-933:AC-24")
def test_a_complete_run_without_case_ids_cannot_be_kept(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    result = measured(target, out, keep=False)
    record = {key: value for key, value in record_of(result).items() if key != "case_ids"}
    write_json(out / "need.json", result | {"record": record})
    fake = FakeNeed()

    with pytest.raises(CodedError, match="case ids") as stopped:
        _ = need(target, out, MODEL, factory=fake.open, keep=True)

    assert stopped.value.code == "run-directory-in-use" and fake.opened == 0
    assert not records_file(target).exists()


@pytest.mark.ac("gh-933:AC-24")
def test_the_observed_model_is_the_key_when_the_record_holds_one(tmp_path: Path) -> None:
    target = write_skill(tmp_path)
    seen: dict[str, object] = {"model": "claude-observed"}
    first = record_of(measured(target, tmp_path / "first", FakeNeed(skill=seen, control=seen), keep=True))

    same = record_of(measured(target, tmp_path / "second", FakeNeed(skill=seen, control=seen),
                              model="an-alias", keep=True))
    unseen = record_of(measured(target, tmp_path / "third", keep=True))

    assert first["observed_model"] == "claude-observed" and same["requested_model"] == "an-alias"
    assert records(target) == [same, unseen]


@pytest.mark.ac("gh-933:AC-24")
def test_a_keep_leaves_the_decision_of_a_person_unchanged(tmp_path: Path) -> None:
    target = write_skill(tmp_path)
    write_json(records_file(target), {"version": 1, "records": [], "decision": DECISION})

    result = measured(target, tmp_path / "run", keep=True)

    assert document(target) == {"version": 1, "records": [record_of(result)], "decision": DECISION}


@pytest.mark.ac("gh-933:AC-37")
def test_a_record_without_routing_keeps_the_earlier_routing_and_a_new_probe_replaces_it(tmp_path: Path) -> None:
    trigger: dict[str, object] = {"name": "t1", "prompt": "START the report", "kind": "trigger"}
    target = write_skill(tmp_path, [entry("c1"), trigger])
    probed = record_of(measured(target, tmp_path / "first", keep=True, routing=True))

    plain = record_of(measured(target, tmp_path / "second", keep=True))

    assert "routing" not in plain
    assert records(target) == [plain | {"routing": probed["routing"]}]

    write_json(records_file(target), {"version": 1, "records": [plain | {"routing": {"catalog_hash": "old"}}]})
    again = record_of(measured(target, tmp_path / "third", keep=True, routing=True))

    assert records(target) == [again]


@pytest.mark.ac("gh-933:AC-24")
def test_a_kept_merge_that_exceeds_the_reader_limit_leaves_the_original_bytes(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    _ = measured(target, out)
    decision = dict(DECISION)
    initial: dict[str, object] = {"version": 1, "records": [], "decision": decision}
    compact = json.dumps(initial, separators=(",", ":")).encode()
    decision["reason"] += "x" * (FILE_LIMIT - len(compact) - 1)
    before = json.dumps(initial, separators=(",", ":")).encode()
    assert len(before) == FILE_LIMIT - 1
    _ = records_file(target).write_bytes(before)

    with pytest.raises(CodedError, match="archive older records") as stopped:
        _ = need(target, out, MODEL, factory=FakeNeed().open, keep=True)

    assert stopped.value.code == "need-records-too-large"
    assert "retry the same completed run" in str(stopped.value)
    assert records_file(target).read_bytes() == before


@pytest.mark.parametrize("text", [
    "{",
    json.dumps({"version": 2, "records": []}),
    json.dumps({"version": 1, "records": [], "notes": "mine"}),
    json.dumps({"version": 1, "records": [], "decision": DECISION | {"choice": "delete"}}),
    json.dumps({"version": 1, "records": [], "decision": DECISION | {"reason": " "}}),
    json.dumps({"version": 1, "records": [], "decision": {"choice": "keep"}}),
    json.dumps({"version": 1, "records": [], "decision": DECISION | {"by": "me"}}),
    json.dumps({"version": 1, "records": [], "decision": None}),
])
@pytest.mark.ac("gh-933:AC-24")
def test_an_unreadable_file_stops_before_a_model_call_and_stays_unchanged(tmp_path: Path, text: str) -> None:
    target, fake = write_skill(tmp_path), FakeNeed()
    _ = records_file(target).write_text(text)

    with pytest.raises(CodedError) as stopped:
        _ = need(target, tmp_path / "run", MODEL, factory=fake.open, keep=True)

    assert stopped.value.code == "need-records-unreadable" and fake.opened == 0
    assert records_file(target).read_text() == text


@pytest.mark.ac("gh-933:AC-24")
def test_a_symlinked_record_file_is_refused(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    elsewhere = tmp_path / "elsewhere.json"
    write_json(elsewhere, {"version": 1, "records": []})
    _ = measured(target, out, keep=False)
    records_file(target).symlink_to(elsewhere)
    before = elsewhere.read_text()

    with pytest.raises(CodedError) as stopped:
        _ = need(target, out, MODEL, factory=FakeNeed().open, keep=True)

    assert stopped.value.code == "need-records-unreadable"
    assert records_file(target).is_symlink() and elsewhere.read_text() == before


@pytest.mark.ac("gh-933:AC-24")
def test_a_stop_or_a_failed_run_with_keep_writes_nothing_into_the_skill(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    before = tree_digest(target)

    with pytest.raises(CodedError, match="the fake stops here"):
        _ = measured(target, out, FakeNeed(fail_after=2), keep=True)
    with pytest.raises(CodedError) as again:
        _ = need(target, out, MODEL, factory=FakeNeed().open, keep=True)

    assert again.value.code == "need-run-incomplete" and tree_digest(target) == before


@pytest.mark.ac("gh-933:AC-24")
def test_a_later_keep_on_a_complete_run_writes_its_record_with_no_model_call(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    result = measured(target, out, keep=False)
    assert not records_file(target).exists() and "kept" not in result
    fake = FakeNeed()

    first = need(target, out, MODEL, factory=fake.open, keep=True)
    written = records_file(target).read_bytes()
    second = need(target, out, MODEL, factory=fake.open, keep=True)

    assert first == second == result | {"kept": str(records_file(target))}
    assert records(target) == [record_of(result)] and records_file(target).read_bytes() == written
    assert fake.opened == 0


@pytest.mark.ac("gh-933:AC-24")
def test_a_keep_never_replaces_a_newer_record(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    result = measured(target, out, keep=False)
    newer = record_of(result) | {"date": "2999-01-01T00:00:00Z"}
    write_json(records_file(target), {"version": 1, "records": [newer]})
    before = records_file(target).read_bytes()

    with pytest.raises(CodedError) as stopped:
        _ = need(target, out, MODEL, factory=FakeNeed().open, keep=True)

    assert stopped.value.code == "need-record-newer" and "--no-keep" in str(stopped.value)
    assert records_file(target).read_bytes() == before
    assert need(target, out, MODEL, factory=FakeNeed().open, keep=False) == result


@pytest.mark.ac("gh-933:AC-24")
@pytest.mark.parametrize("older", [False, True])
def test_a_keep_replaces_a_record_of_the_same_date_or_an_older_one(tmp_path: Path, older: bool) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    record = record_of(measured(target, out, keep=False))
    old = record | {"suite_hash": "old"} | ({"date": "2000-01-01T00:00:00Z"} if older else {})
    write_json(records_file(target), {"version": 1, "records": [old]})

    _ = need(target, out, MODEL, factory=FakeNeed().open, keep=True)

    assert records(target) == [record]


@pytest.mark.ac("gh-933:AC-24")
def test_a_keep_replaces_only_the_record_of_the_same_kinds(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    record = record_of(measured(target, out, keep=False))
    journey, both = record | {"kinds": ["journey"]}, record | {"kinds": ["task", "journey"]}
    write_json(records_file(target), {"version": 1, "records": [journey, both]})

    result = need(target, out, MODEL, factory=FakeNeed().open, keep=True)
    _ = _need_keep.keep_record(target, result | {"record": record | {"kinds": ["journey", "task"]}})

    assert records(target) == [journey, record | {"kinds": ["journey", "task"]}, record]  # The order has no meaning.


@pytest.mark.ac("gh-933:AC-24")
def test_the_run_keeps_its_record_by_default_and_the_question_names_the_file(tmp_path: Path) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, MODEL, factory=FakeNeed().open)
    assert str(records_file(target)) in cast(str, stopped.value.data["question"])
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, MODEL, factory=FakeNeed().open, keep=False)
    assert "need.json" not in cast(str, stopped.value.data["question"])

    result = measured(target, out)

    assert result["kept"] == str(records_file(target)) and records(target) == [record_of(result)]


@pytest.mark.ac("gh-933:AC-24")
@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_a_read_only_skill_stops_before_a_model_call_unless_the_run_does_not_keep(tmp_path: Path) -> None:
    target, fake = write_skill(tmp_path), FakeNeed()
    (target / "evals").chmod(0o500)
    try:
        with pytest.raises(CodedError) as stopped:
            _ = need(target, tmp_path / "run", MODEL, factory=fake.open)
        assert stopped.value.code == "need-records-read-only" and "--no-keep" in str(stopped.value)
        assert fake.opened == 0
        assert "kept" not in measured(target, tmp_path / "run", keep=False)
    finally:
        (target / "evals").chmod(0o700)


def _hold(target: Path) -> int:
    held = os.open(target / "evals", os.O_RDONLY)
    fcntl.flock(held, fcntl.LOCK_EX)
    return held


@pytest.mark.ac("gh-933:AC-24")
def test_a_keep_stops_when_another_keep_holds_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = write_skill(tmp_path), tmp_path / "run"
    _ = measured(target, out, keep=False)
    before = tree_digest(target)
    monkeypatch.setattr(_need_keep, "LOCK_SECONDS", 0, raising=False)
    held = _hold(target)
    try:
        with pytest.raises(CodedError) as stopped:
            _ = need(target, out, MODEL, factory=FakeNeed().open, keep=True)
    finally:
        os.close(held)

    assert stopped.value.code == "need-records-locked" and tree_digest(target) == before


@pytest.mark.ac("gh-933:AC-24")
def test_two_keeps_at_once_keep_both_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = write_skill(tmp_path)
    first = measured(target, tmp_path / "first", keep=False)
    other = first | {"record": record_of(first) | {"requested_model": "claude-other-model"}}
    inside, release = Event(), Event()

    def slow(path: Path, data: bytes, *, mode: int) -> object:
        if not inside.is_set():
            inside.set()
            assert release.wait(30)
        return write_bytes(path, data, mode=mode)

    holder = Thread(target=_need_keep.keep_record, args=(target, first))

    def finish_the_holder(_: float) -> None:
        release.set()
        holder.join(30)

    monkeypatch.setattr(_need_keep, "write_bytes", slow)
    monkeypatch.setattr(_need_keep, "sleep", finish_the_holder, raising=False)
    holder.start()
    assert inside.wait(30)
    _ = _need_keep.keep_record(target, other)
    release.set()
    holder.join(30)

    assert sorted(cast(str, record["requested_model"]) for record in records(target)) == ["claude-other-model", MODEL]
