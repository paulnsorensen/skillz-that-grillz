"""Refuse invalid visibility, malformed records, and incomplete stored evidence."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from case_rerun_support import CaseCli, approval, local_cli as local_cli, saved, set_visibility
from skillz_experiments._records import read, write
from support import call_cli, snapshot


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize("visibility", ["private", None, "missing"])
def test_refuses_explicit_private_or_invalid_visibility(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli, visibility: object,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    cli = call_cli if visibility == "private" else local_cli
    flags = approval(args, tmp_path, cli=cli)
    assert "--approve-send" in flags
    set_visibility(scenario, visibility)
    before = snapshot(scenario.out), snapshot(scenario.target)
    for extras in ([], flags):
        status, result, error = cli([*args, *extras], tmp_path)
        assert status == 3 and not result and "marked private or with invalid visibility" in error
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-4")
def test_refuses_conflicting_visibility_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    set_visibility(scenario, "public")
    flags = approval(args, tmp_path, cli=local_cli)
    manifest = scenario.out / "cases.json"
    text = manifest.read_text(encoding="utf-8")
    assert '"visibility": "public"' in text
    _ = manifest.write_text(text.replace('"visibility": "public"', '"visibility": "private", "visibility": "public"'),
                            encoding="utf-8")
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(tmp_path / "state")
    for extras in ([], flags):
        status, result, error = local_cli([*args, *extras], tmp_path)
        assert status == 3 and not result and "cannot read a valid cases.json" in error
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(tmp_path / "state")) == before


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize(("invalid", "reason"), [
    ("run-schema", "run record schema"), ("dataset", "dataset differs"), ("rows", "must be lists"),
    ("absent-outcome", "no stored outcome"), ("failed-outcome", "no stored outcome"),
    ("split", "outcome split"), ("repeat", "numbered repeat"), ("duplicate-repeat", "duplicate stored repeat"),
    ("extra-local-case", "just the selected case"), ("bad-local-case", "cannot validate"),
])
def test_refuses_incomplete_or_inconsistent_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli, invalid: str, reason: str,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    cli = call_cli if invalid == "bad-local-case" else local_cli
    flags = approval(args, tmp_path, cli=cli)
    record = scenario.out / "run.json"
    document = read(record)
    outcomes = cast(list[dict[str, object]], document["outcomes"])
    if invalid == "run-schema":
        document["schema_version"] = "unsupported"
    elif invalid == "dataset":
        document["dataset_hash"] = "not-the-frozen-dataset"
    elif invalid == "rows":
        document["outcomes"] = None
    elif invalid == "absent-outcome":
        document["outcomes"] = []
    elif invalid == "failed-outcome":
        outcomes[0]["status"] = "evaluation-failed"
    elif invalid == "split":
        outcomes[0]["split"] = "train"
    elif invalid == "repeat":
        outcomes[0]["repeat"] = None
    elif invalid == "duplicate-repeat":
        outcomes.extend(outcomes[:])
    elif invalid == "extra-local-case":
        write(tmp_path / "trusted.json", scenario.draft)
    else:
        write(tmp_path / "trusted.json", {"PRIVATE-INVALID-DRAFT": True})
    write(record, document)
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, result, error = cli([*args, *flags], tmp_path)
    assert status == 3 and not result and reason in error, (status, result, error)
    assert "PRIVATE-" not in error
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before
