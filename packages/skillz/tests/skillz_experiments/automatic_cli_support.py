"""Exercise the real automatic CLI install, validation, and export paths."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from typing import cast
from zipfile import ZipFile

import pytest
from wedge import SiteLayer, WedgeConfig, load_targets

from default_token_support import count_field as _count, read_record as _record, usage as _usage
from fake_provider import search_approval
from offload_wheels import copy_local_offload_wheels
from skillz_experiments._candidate import NEW_CLI, Candidate
from skillz_experiments._cases import Case, CodedError, digest, mapping
from skillz_experiments._new_cli import NewCli
from claude_run import run
from skillz_experiments.run import Stop, _auto_cli, _export, _open, _session, export
from skillz_experiments.run._phase_record import PhaseRecord
from skillz_experiments.search import Edit
from test_run_search import MODEL, Provider, Search
from test_search_objective import Approver, Drafter, Maker


_SORT_COMMAND = """import fromargs

app = fromargs.App("sort-records")

@app.default
def sort_records(records: list[str]) -> list[str]:
    return sorted(records)

def main() -> int:
    return app.run()
"""
_ARCHIVE = "scripts/sort-records.pyz"


@pytest.fixture(scope="session")
def offload_wheelhouse(tmp_path_factory: pytest.TempPathFactory) -> Path:
    wheelhouse = tmp_path_factory.mktemp("locked-offload-wheels")
    copy_local_offload_wheels(_auto_cli.project_files()["uv.lock"], wheelhouse, os.environ)
    return wheelhouse


def _reuse_equal_builds(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Build each distinct input once, and return the digest of the inputs of every build request.

    A resumed run builds the winner again, and one build is most of the test time. The wedge tests prove that equal
    inputs give equal bytes, so here only the inputs of the second request must be equal.
    """
    real = cast(Callable[[SiteLayer, NewCli], bytes], getattr(_auto_cli, "_build"))
    requests: list[str] = []
    archives: dict[str, bytes] = {}

    def build(layer: SiteLayer, cli: NewCli) -> bytes:
        installed = {path.relative_to(layer.path).as_posix(): sha256(path.read_bytes()).hexdigest()
                     for path in layer.path.rglob("*") if path.is_file()}
        requests.append(digest({"key": layer.key, "installed": installed, "cli": repr(cli)}))
        if requests[-1] not in archives:
            archives[requests[-1]] = real(layer, cli)
        return archives[requests[-1]]

    monkeypatch.setattr(_auto_cli, "_build", build)
    return requests


def _limit_bytecode(monkeypatch: pytest.MonkeyPatch, pythons: tuple[str, ...]) -> None:
    """Build a real archive with bytecode for `pythons` only: each Python that production supports adds a compile process.

    The wedge tests build and run an archive with the bytecode of every supported Python. The lifecycle test keeps the
    bytecode of the Python that runs the archive. The recovery test checks the saved project, so it keeps none.
    """
    real = cast(Callable[[NewCli], WedgeConfig], getattr(_auto_cli, "_target"))

    def target(cli: NewCli) -> WedgeConfig:
        config = real(cli)
        assert set(pythons) < set(config.bytecode), config.bytecode
        return replace(config, bytecode=pythons)

    monkeypatch.setattr(_auto_cli, "_target", target)


def check_automatic_cli_build(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, interrupt_setup: bool, offload_wheelhouse: Path) -> None:
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_NO_INDEX", "1")
    monkeypatch.setenv("UV_FIND_LINKS", str(offload_wheelhouse))
    _limit_bytecode(monkeypatch, () if interrupt_setup else (f"{sys.version_info.major}.{sys.version_info.minor}",))
    builds = _reuse_equal_builds(monkeypatch)
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(50_000)}
    state.score_of = lambda _text, _split: 0.25
    seen: dict[str, bytes] = {}
    evaluate = Provider.evaluate

    def capture(provider: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
                checks: object = None) -> dict[str, object]:
        result = evaluate(provider, candidate, case, holdout=holdout, checks=checks)
        if _ARCHIVE in candidate.files["SKILL.md"]:
            data = candidate.frozen[_ARCHIVE]
            assert seen.setdefault("holdout" if holdout else "validation", data) == data
            return result | {"usage": _usage(35_000)}
        return result | {"usage": _usage(50_000)}

    def engine(seed: dict[str, str], _edit: Edit, _train: list[object], validation: list[object],
               score: Callable[[dict[str, str], object], object], _propose: object,
               *, phases: PhaseRecord, **_options: object) -> str:
        assert NEW_CLI in seed
        if "validation" in seen:
            return "metric-count"
        phases.open()
        phases.switch("stall")
        value = f'name = "sort-records"\nmodule = {json.dumps(_SORT_COMMAND)}\n'
        proposed = {**seed, NEW_CLI: value,
                    "SKILL.md": seed["SKILL.md"].replace("Sort the records by identifier.", f"Run python3 {_ARCHIVE}.")}
        rejected = score(proposed | {NEW_CLI: value + 'dependencies = ["untrusted"]\n'}, validation[0])
        assert isinstance(rejected, tuple) and rejected[0] == 0.0
        assert "validation" not in seen
        for case in validation:
            _ = score(seed, case)
            observation = score(proposed, case)
            assert isinstance(observation, tuple) and observation[0] == pytest.approx(0.25), observation
        raise CodedError("interrupted", "after the automatic CLI validated")

    monkeypatch.setattr(Provider, "evaluate", capture)
    monkeypatch.setattr(_session, "pareto_search", engine)
    # Keep the baseline's two repeats for the holdout too; the fake scores are identical on every repeat.
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory,
            repeats=2)
    approval = search_approval(target, out, MODEL)
    baseline_calls = _count(_record(out), "calls")
    project_inode = None
    if interrupt_setup:
        before = (state.search_calls, state.holdout_calls, state.invokes)
        rename = Path.rename

        def stop_after_rename(source: Path, destination: Path | str) -> Path:
            renamed = rename(source, destination)
            if renamed == out / "auto-cli":
                raise InterruptedError("after sealing setup")
            return renamed

        with monkeypatch.context() as interrupted:
            interrupted.setattr(Path, "rename", stop_after_rename)
            with pytest.raises((CodedError, InterruptedError), match="after sealing setup"):
                _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        assert _record(out)["plan_mode"] == "baseline"
        with pytest.raises(Stop) as unapproved:
            _ = run(target, out, MODEL, live=True, search=True, factory=state.factory)
        assert unapproved.value.code == "budget-unapproved"
        project = out / "auto-cli"
        artifact = project / "unexpected"
        _ = artifact.write_text("leave this alone")
        with pytest.raises(CodedError, match="unexpected automatic fromargs project artifacts"):
            _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        assert artifact.read_text() == "leave this alone"
        artifact.unlink()

        key = project / "layer.key"
        original_key = key.read_bytes()
        key.unlink()
        key.symlink_to(project / "uv.lock")
        with pytest.raises(CodedError, match="layer or key is not a plain artifact"):
            _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        assert key.is_symlink()
        key.unlink()
        _ = key.write_bytes(original_key)

        layer_entry = project / "layer" / "unexpected.py"
        _ = layer_entry.write_text("changed layer")
        read_bytes = Path.read_bytes

        def read_non_layer(path: Path) -> bytes:
            assert path != layer_entry, "layer validation must not buffer the unexpected file"
            return read_bytes(path)

        with monkeypatch.context() as stream_check:
            stream_check.setattr(Path, "read_bytes", read_non_layer)
            with pytest.raises(CodedError, match="automatic fromargs layer changed"):
                _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
        assert layer_entry.read_text() == "changed layer"
        layer_entry.unlink()

        project_inode = project.stat().st_ino
        assert (state.search_calls, state.holdout_calls, state.invokes) == before
    _check_missing_project_before_provider(target, out, approval)
    with pytest.raises(CodedError, match="after the automatic CLI validated"):
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    if project_inode is not None:
        assert (out / "auto-cli").stat().st_ino == project_inode
    assert _count(mapping(_record(out)["budget"]), "prior_calls") == baseline_calls
    assert _record(out)["edit"] == "prose+cli"
    with monkeypatch.context() as newer:
        newer.setattr(_open, "engine_hash", lambda: "new engine")
        with pytest.raises(ValueError, match="evaluator differs from the frozen record"):
            _ = run(target, out, MODEL, live=True, factory=state.factory)
    best = mapping(_record(out)["best_validated"])
    assert mapping(best["files"]).get(NEW_CLI), _record(out)["search"]
    lock = out / "auto-cli" / "uv.lock"
    locked = lock.read_bytes()
    _ = lock.write_bytes(locked + b"\n# changed\n")
    try:
        with pytest.raises(CodedError, match="automatic fromargs project changed"):
            _ = run(target, out, MODEL, live=True, factory=state.factory)
    finally:
        _ = lock.write_bytes(locked)
    _ = run(target, out, MODEL, live=True, factory=state.factory)
    result = _record(out)
    assert result["winner_hash"] == best["identity"]
    assert mapping(result["gate"])["verdict"] == "promote-cheaper"
    replay_record = mapping(result["replay"])
    assert replay_record["reasons"] == [], replay_record
    assert seen["validation"] == seen["holdout"]
    assert len(builds) == 2 and len(set(builds)) == 1, "the resumed run must rebuild from the same inputs"
    archive = tmp_path / "sort.pyz"
    _ = archive.write_bytes(seen["holdout"])
    with ZipFile(archive) as built:
        trees = {name.split("/")[0] for name in built.namelist() if name.startswith("cpython-")}
    assert trees == (set() if interrupt_setup else {sys.implementation.cache_tag}), trees
    completed = subprocess.run([sys.executable, str(archive), "--json", "b", "a"], check=True, cwd=tmp_path,
                               env=os.environ | {"SHIV_ROOT": str(tmp_path / "shiv")}, capture_output=True, text=True)
    assert json.loads(completed.stdout) == ["a", "b"]
    destination = tmp_path / "export"
    with monkeypatch.context() as newer:
        newer.setattr(_export, "engine_hash", lambda: "new engine")
        newer.setattr(_auto_cli, "project_files", lambda: {"pyproject.toml": "new project", "uv.lock": "new lock"})
        assert export(out, destination)["patches"] == ["candidate.patch"]
    assert digest({"candidate.patch": (destination / "candidate.patch").read_text()}) == replay_record["patch_digest"]
    _ = lock.write_bytes(locked + b"\n# changed after replay\n")
    try:
        with pytest.raises(CodedError, match="automatic fromargs project changed"):
            _ = export(out, tmp_path / "changed-export")
        assert not (tmp_path / "changed-export").exists()
    finally:
        _ = lock.write_bytes(locked)
    replay = out / "replay" / "skill"
    for name in ("wedge.toml", "pyproject.toml", "uv.lock", "src/sort_records/__init__.py"):
        assert (replay / name).is_file() and not (target / name).exists()
    (config,) = load_targets(replay)
    assert (config.name, config.entry, config.source) == ("sort-records", "sort_records:main", "src/sort_records")
    assert not (target / _ARCHIVE).exists()


def _check_missing_project_before_provider(target: Path, out: Path, approval: int) -> None:
    def stop_at_provider(*_args: object) -> Provider:
        raise CodedError("test-provider-open", "provider factory reached")

    with pytest.raises(CodedError, match="provider factory reached"):
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=stop_at_provider)
    path = out / "run.json"
    approved = path.read_bytes()
    without_project = _record(out)
    policy = mapping(mapping(without_project["estimate"])["default_token_phase"])
    assert "setup" in policy
    _ = without_project.pop("auto_cli")
    try:
        without_slot = _record(out)
        cast(list[str], without_slot["editable"]).remove(NEW_CLI)
        _ = path.write_text(json.dumps(without_slot))
        with pytest.raises(CodedError) as changed:
            _ = run(target, out, MODEL, live=True, factory=stop_at_provider)
        assert changed.value.code == "run-record-tampered", changed.value.code
        for omit_setup in (False, True):
            if omit_setup:
                _ = policy.pop("setup")
            _ = path.write_text(json.dumps(without_project))
            with pytest.raises(CodedError, match="automatic fromargs project identity is missing") as missing:
                _ = run(target, out, MODEL, live=True, factory=stop_at_provider)
            assert missing.value.code == "run-record-tampered"
    finally:
        _ = path.write_bytes(approved)
