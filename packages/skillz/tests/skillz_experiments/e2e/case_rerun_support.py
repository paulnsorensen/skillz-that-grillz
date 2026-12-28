"""Build synthetic rerun inputs and drive the real CLI."""
from __future__ import annotations

import json
import tempfile
from collections.abc import Callable, Generator
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._candidate import NEW_CLI, Candidate
from skillz_experiments._cases import CodedError, digest
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME, IntakeCase, case_hash, freeze, intake_contract, load_draft
from skillz_experiments._new_cli import parse_value
from skillz_experiments._records import SCHEMA_VERSION, read, write
from skillz_experiments.harness import Configuration, Harness
from skillz_experiments.run._auto_cli import expansion, project_files
from support import Scenario, call_cli, cli_error, make_scenario, make_vendor_bin, read_cases, read_events, snapshot

CaseCli = Callable[[list[str], Path], tuple[int, dict[str, object], str]]


def saved(base: Path, monkeypatch: pytest.MonkeyPatch, harness: str, mode: str = "rerun-normal",
          arm: str = "seed", *, partial: bool = False, judged: bool = True,
          kind: str = "task") -> tuple[Scenario, Path, list[str]]:
    monkeypatch.setenv("XDG_STATE_HOME", str(base / "state"))
    scenario = make_scenario(base)
    if judged:
        contract_file = scenario.target / "evals/autoimprove.json"
        write(contract_file, read(contract_file) | {"kinds": {kind: {"grader": "judge", "rubric": "Match the reference."}}})
    contract = intake_contract(scenario.target)
    seed = Candidate.capture(scenario.target, [], contract).identity
    if arm == "winner":
        _ = (scenario.target / "SKILL.md").write_text(scenario.original.replace("Copy fixture.md unchanged.", "Uppercase fixture.md."))
    selected = Candidate.capture(scenario.target, [], contract).identity
    case_file = base / "trusted.json"
    _ = case_file.write_text(json.dumps(scenario.draft[:1]))
    draft, = load_draft(case_file)
    case = IntakeCase(draft.identifier, draft.family, kind, draft.request, draft.source, draft.files,
                      draft.expected, split="validation")
    hidden = replace(case, identifier="hidden", family="hidden", split="holdout", request="UNRELATED-HOLDOUT")
    manifest = scenario.out / "cases.json"
    freeze(manifest, [case, hidden], 1, case_hash([case, hidden], 1))
    # Keep synthetic process state outside the saved run.
    vendor = replace(scenario, out=base / "vendor")
    vendor.out.mkdir()
    binary = make_vendor_bin(vendor, base, harness, mode)
    monkeypatch.setenv("PATH", str(binary), prepend=":")
    identity = Configuration.single(harness, "offline-test").identity()
    outcome = {"case_id": case.identifier, "case_hash": digest(case.identifier), "split": "validation",
               "arm": "baseline" if partial else "search", "repeat": 0, "candidate_hash": selected,
               "scores": {"judge": 0.5}} | ({} if partial else {"search_candidate": selected})
    write(scenario.out / "run.json", {
        "schema_version": SCHEMA_VERSION, "run_id": "offline-fixture", "dataset_hash": digest(read(manifest)),
        "contract": contract.data(), "contract_hash": contract.identity, "harness": identity,
        "target_root": "/not-a-local-target", "command": ["/not-a-local-launcher"],
        "seed_hash": seed, "approve_budget": 999, "approve_cases": "old-approval",
        **({"winner_hash": selected} if arm == "winner" else {}),
        "outcomes": [outcome, outcome | {"case_id": hidden.identifier, "split": "holdout"},
                     outcome | {"arm": "search", "search_candidate": "another-candidate"}],
    })
    args = ["rerun", str(scenario.out), "--target", str(scenario.target), "--case-file", str(case_file),
            "--case", case.identifier, "--arm", arm, "--harness", harness, "--model", "offline-test", "--json"]
    return scenario, vendor.out / "vendor.jsonl", args


@pytest.fixture
def scratch(monkeypatch: pytest.MonkeyPatch) -> Generator[Path]:
    # Use a short path without the harness-managed /tmp/.git ancestor.
    with tempfile.TemporaryDirectory(prefix="sz-", dir="/var/tmp") as directory:
        monkeypatch.setenv("TMPDIR", directory)
        monkeypatch.setattr(tempfile, "tempdir", directory)
        yield Path(directory)


def approval(args: list[str], base: Path, *, send: bool = True, cli: CaseCli = call_cli) -> list[str]:
    status, preview, error = cli(args, base)
    assert status == 0, error
    flags = ["--live", "--approve-rerun", str(preview["approval"]),
             "--approve-budget", str(cast(dict[str, int], preview["estimate"])["calls"])]
    return flags + ["--approve-send"] if send and preview["visibility"] == "missing" else flags


def check_failed_rerun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, harness: str, mode: str, reason: str, calls: list[str],
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness, mode=mode)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    flags = approval(args, tmp_path)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and reason in error and "no retry" in error, (status, result, error)
    assert f"after {sum(call != 'sandbox-probe' for call in calls)} claimed calls" in error
    assert "PRIVATE-RERUN-DIAGNOSTIC" not in error
    assert [entry["role"] for entry in read_events(log.parent)] == calls
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


def change(args: list[str], option: str, value: str) -> None:
    args[args.index(option) + 1] = value


def set_visibility(scenario: Scenario, value: object) -> None:
    manifest = scenario.out / "cases.json"
    document = read(manifest)
    cast(list[dict[str, object]], document["cases"])[0]["visibility"] = value
    write(manifest, document)
    record = scenario.out / "run.json"
    write(record, read(record) | {"dataset_hash": digest(document)})

@pytest.fixture
def local_cli(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> CaseCli:
    """Call the real CLI parser in process for refusals that cannot start a provider."""
    def invoke(args: list[str], home: Path) -> tuple[int, dict[str, object], str]:
        with monkeypatch.context() as env:
            env.setenv("HOME", str(home))
            env.delenv("CODEX_HOME", raising=False)
            env.delenv("CLAUDE_CONFIG_DIR", raising=False)
            env.chdir(home)
            status = main(args)
        output = capsys.readouterr()
        data = cast(dict[str, object], json.loads(output.out)) if output.out.strip() else {}
        return status, data, output.err

    return invoke


def check_rerun_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, local_cli: CaseCli,
    harness_name: str, mode: str, code: str, failure: str | None, *, judge_score: float | None = None,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness_name, mode=mode)
    flags = approval(args, tmp_path, cli=local_cli)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    close = Harness.close

    def failed_close(harness: Harness) -> None:
        close(harness)
        raise CodedError(code, "PRIVATE-FAKE-LOGIN-ERROR")

    monkeypatch.setattr(Harness, "close", failed_close)
    status, result, error = local_cli([*args, *flags], tmp_path)
    calls = 8 if harness_name == "claude" else 1
    if failure is None:
        assert status == 0 and result["status"] == "scored" and result["live_calls"] == calls, error
        assert result["judge_score"] is not None and not error
    else:
        assert status == 3 and not result and failure in error
        assert f"after {calls} claimed calls" in error and "no retry" in error
        if code == "credential-changed":
            assert code in error and "Check provider charges" in error
            if judge_score is None:
                assert "Judge score" not in error
            else:
                assert f"Judge score: {judge_score}." in error, error
    assert "PRIVATE-FAKE-LOGIN-ERROR" not in error + str(result)
    events = read_events(log.parent)
    roles = ["preflight"] * 6 + ["task", "judge"] if harness_name == "claude" else ["sandbox-probe"] * 3 + ["task"]
    assert [entry["role"] for entry in events] == roles
    status, result, error = local_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "preview first" in error
    assert read_events(log.parent) == events
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


def check_reserved_slot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, new_winner: bool,
                        auto_value: str | None = None, cli: CaseCli = call_cli) -> None:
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
    status, plan, error = cli(command, tmp_path)
    assert status == 1 and cli_error(error)["code"] == "cases-unapproved", (plan, error)
    estimate = cast(dict[str, int], plan["estimate"])
    status, _, error = cli([*command, "--approve-cases", str(plan["case_hash"]),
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
    archive = "scripts/sort-lines.pyz"
    archive_bytes = b"PK\x00original archive"
    module_path = None
    if new_winner:
        generated = auto_value is not None and bool(auto_value.strip())
        instruction = "Run python3 scripts/sort-lines.pyz." if generated else "Sort the input."
        prose = seed["SKILL.md"].replace("Sort the lines in fixture.md.", instruction)
        _ = (scenario.target / "SKILL.md").write_text(prose)
        winner_files = seed | {"SKILL.md": prose}
        project = project_files() if auto_value is not None else {}
        if auto_value is not None:
            winner_files[NEW_CLI] = auto_value
            record |= {"winner": winner_files, "auto_cli": digest(project)}
        if auto_value is not None and generated:
            proposal = parse_value(auto_value)
            built = Candidate(winner_files | expansion(proposal, project), (), intake_contract(scenario.target),
                              {archive: archive_bytes})
            built.materialize(scenario.target)
            module_path = scenario.target / proposal.path
            winner = built.identity
        else:
            winner = digest(winner_files)
        assert winner != record["seed_hash"]
        outcome = {"arm": "search", "search_candidate": winner}
    write(record_path, record | {"winner_hash": winner, "outcomes": [outcome | {
        "case_id": identifier, "case_hash": digest(identifier), "split": "validation",
        "repeat": 0, "candidate_hash": winner, "scores": {"judge": 0.5},
    }]})
    if auto_value is None:
        _ = (scenario.target.parent / "wedge.toml").write_text("# added after the run\n")
    arms = ("winner",) if new_winner else ("seed", "winner")
    args[1] = str(ordinary)
    change(args, "--case", identifier)
    before = snapshot(ordinary), snapshot(scenario.target)
    for arm in arms:
        change(args, "--arm", arm)
        status, preview, error = cli(args, tmp_path)
        assert status == 0 and preview["arm"] == arm and preview["live_calls"] == 0, error
        assert (snapshot(ordinary), snapshot(scenario.target)) == before
    assert not log.exists()
    if module_path is not None:
        module = module_path.read_text(encoding="utf-8")
        _ = module_path.write_text(module + "\n# local edit\n", encoding="utf-8")
        status, result, error = cli(args, tmp_path)
        assert status == 3 and not result and "frozen candidate" in error
        _ = module_path.write_text(module, encoding="utf-8")

        archive_path = scenario.target / archive
        _ = archive_path.write_bytes(b"PK\x00changed archive")
        status, result, error = cli(args, tmp_path)
        assert status == 3 and not result and "frozen candidate" in error
        _ = archive_path.write_bytes(archive_bytes)
    elif auto_value is None and new_winner:
        complete = read(record_path)
        write(record_path, complete | {"seed": seed | {NEW_CLI: "nonempty"}})
        status, result, error = cli(args, tmp_path)
        assert status == 3 and not result and "frozen candidate" in error
        write(record_path, complete)

    reserved = scenario.target / NEW_CLI
    _ = reserved.write_text("")
    status, result, error = cli(args, tmp_path)
    assert status == 3 and not result and error
    reserved.unlink()

    _ = (scenario.target / "SKILL.md").write_text(scenario.original)
    for arm in arms:
        change(args, "--arm", arm)
        status, result, error = cli(args, tmp_path)
        assert status == 3 and not result and "frozen candidate" in error
    assert not log.exists()
