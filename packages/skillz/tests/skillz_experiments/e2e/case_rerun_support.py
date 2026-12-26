"""Build synthetic rerun inputs and drive the real CLI."""
from __future__ import annotations

import json
import tempfile
from collections.abc import Callable, Generator
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import digest
from skillz_experiments._cli import main
from skillz_experiments._intake import IntakeCase, case_hash, freeze, intake_contract, load_draft
from skillz_experiments._records import SCHEMA_VERSION, read, write
from skillz_experiments.harness import Configuration
from support import Scenario, call_cli, make_scenario, make_vendor_bin, read_events, snapshot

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
