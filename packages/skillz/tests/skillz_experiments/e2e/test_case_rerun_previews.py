"""Preview selected rerun arms through real CLI processes."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from case_rerun_support import change, saved
from skillz_experiments._candidate import NEW_CLI
from skillz_experiments._cases import digest
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
from support import call_cli, cli_error, read_cases, snapshot


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.parametrize(("harness", "arm", "preflight"), [("codex", "seed", 0), ("claude", "winner", 6)])
def test_free_rerun_preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: str, arm: str, preflight: int) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness, arm=arm)
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, shown, error = call_cli(args, tmp_path)
    assert status == 0, error
    assert shown["source"] == "rerun-preview"
    assert shown["arm"] == arm
    assert shown["estimate"] == {"preflight": preflight, "task": 1, "judge": 1, "calls": preflight + 2, "retries": 0}
    assert shown["live_calls"] == 0
    assert shown["visibility"] == "missing"
    disclosure = str(shown["disclosure"])
    assert "matching local case to the model provider" in disclosure
    assert harness in disclosure and "visibility label is missing" in disclosure and "--approve-send" in disclosure
    assert isinstance(shown["approval"], str) and len(shown["approval"]) == 64
    status, second, error = call_cli(args, tmp_path)
    assert status == 0 and second["approval"] != shown["approval"], error
    folder = tmp_path / "state/skillz/rerun-approvals"
    assert folder.stat().st_mode & 0o777 == 0o700
    pending = list(folder.iterdir())
    assert len(pending) == 2
    assert all(path.name not in {shown["approval"], second["approval"]} and path.read_bytes() == b""
               and path.stat().st_mode & 0o777 == 0o600 for path in pending)
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-3")
def test_previews_seed_from_partial_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, log, args = saved(tmp_path, monkeypatch, "codex", partial=True)
    status, preview, error = call_cli(args, tmp_path)
    assert status == 0, error
    assert preview["arm"] == "seed" and preview["live_calls"] == 0
    assert not log.exists()


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize("new_winner", [False, True], ids=["retained-seed", "new-winner"])
def test_previews_reserved_slot_from_ordinary_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new_winner: bool) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    _ = (scenario.target / "SKILL.md").write_text(scenario.original.replace(
        "Copy fixture.md unchanged.", "Sort the lines in fixture.md."))
    # Prepare a real seed without --live; the selected outcome is synthetic.
    ordinary = tmp_path / "ordinary"
    ordinary.mkdir(mode=0o700)
    write(ordinary / DRAFT_NAME, scenario.draft)
    config = tmp_path / "codex.json"
    write(config, {"schema_version": 1, "adapter": "codex"})
    command = ["run", "--target", str(scenario.target), "--out", str(ordinary), "--harness-config", str(config),
               "--model", "offline-test", "--json"]
    status, plan, error = call_cli(command, tmp_path)
    assert status == 1 and cli_error(error)["code"] == "cases-unapproved", (plan, error)
    estimate = cast(dict[str, int], plan["estimate"])
    status, _, error = call_cli([*command, "--approve-cases", str(plan["case_hash"]),
                                 "--approve-budget", str(estimate["calls"])], tmp_path)
    assert status == 1 and cli_error(error)["code"] == "live-required", error
    record_path = ordinary / "run.json"
    record = read(record_path)
    case = next(row for row in read_cases(ordinary) if row["split"] == "validation")
    identifier = str(case["id"])
    write(tmp_path / "trusted.json", [row for row in scenario.draft if row["id"] == identifier])
    seed = cast(dict[str, str], record["seed"])
    assert seed[NEW_CLI] == ""
    winner = record["seed_hash"]
    outcome = {"arm": "baseline"}
    if new_winner:
        prose = seed["SKILL.md"].replace("Sort the lines in fixture.md.", "Sort the input.")
        winner = digest(seed | {"SKILL.md": prose})
        assert winner != record["seed_hash"]
        _ = (scenario.target / "SKILL.md").write_text(prose)
        outcome = {"arm": "search", "search_candidate": winner}
    write(record_path, record | {"winner_hash": winner, "outcomes": [outcome | {
        "case_id": identifier, "case_hash": digest(identifier), "split": "validation",
        "repeat": 0, "candidate_hash": winner, "scores": {"judge": 0.5},
    }]})
    arms = ("winner",) if new_winner else ("seed", "winner")
    args[1] = str(ordinary)
    change(args, "--case", identifier)
    before = snapshot(ordinary), snapshot(scenario.target)
    for arm in arms:
        change(args, "--arm", arm)
        status, preview, error = call_cli(args, tmp_path)
        assert status == 0 and preview["arm"] == arm and preview["live_calls"] == 0, error
        assert (snapshot(ordinary), snapshot(scenario.target)) == before
    assert not log.exists()
    if new_winner:
        complete = read(record_path)
        write(record_path, complete | {"seed": seed | {NEW_CLI: "nonempty"}})
        status, result, error = call_cli(args, tmp_path)
        assert status == 3 and not result and "frozen candidate" in error
        write(record_path, complete)

    reserved = scenario.target / NEW_CLI
    _ = reserved.write_text("")
    status, result, error = call_cli(args, tmp_path)
    assert status == 3 and not result and error
    reserved.unlink()

    _ = (scenario.target / "SKILL.md").write_text(scenario.original)
    for arm in arms:
        change(args, "--arm", arm)
        status, result, error = call_cli(args, tmp_path)
        assert status == 3 and not result and "frozen candidate" in error
    assert not log.exists()


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_previews_exact_custom_judge_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex", kind="output-match")
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, preview, error = call_cli(args, tmp_path)
    assert status == 0 and preview["live_calls"] == 0 and preview["approval"], error
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before
    for change_to_case in ({"source": "session"}, {"expected": {"text": "different"}}):
        write(tmp_path / "trusted.json", [scenario.draft[0] | change_to_case])
        status, result, error = call_cli(args, tmp_path)
        assert status == 3 and not result and "local case differs" in error
    assert not log.exists()
