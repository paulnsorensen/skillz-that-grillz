"""Check that automatic setup requires usage evidence and an available lock path."""
from __future__ import annotations

import signal
import subprocess
from pathlib import Path

import pytest

from default_token_support import usage
from fake_provider import search_approval
from skillz_experiments._cases import CodedError
from claude_run import run
from skillz_experiments.run import Stop
from skillz_experiments.run import _auto_cli
from skillz_experiments.search import Edit
from test_default_token_offload import check_automatic_setup_not_required
from test_run_search import MODEL, Search
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login")


@pytest.mark.ac("gh-875:AC-7")
@pytest.mark.parametrize("opt_out", ["missing-counts", "existing-lock"])
def test_automatic_setup_stays_off_when_prerequisites_are_missing(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, opt_out: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    check_automatic_setup_not_required(tmp_path, make_target, write_draft, approvals, opt_out, monkeypatch)


@pytest.mark.ac("gh-875:AC-7")
@pytest.mark.parametrize(("frozen_cli", "returncode"), [(False, 1), (False, None), (True, 1), (False, -signal.SIGTERM)])
def test_dependency_failure_stops_before_calls(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, frozen_cli: bool, returncode: int | None) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    edit: Edit | None = "prose+cli" if frozen_cli else None
    case_hash, calls = approvals(target, out, edit=edit)
    state = Search(target)
    state.extra = {"usage": usage(50_000)}
    _ = run(target, out, MODEL, live=True, edit=edit, approve_cases=case_hash, approve_budget=calls,
            factory=state.factory)
    approval = search_approval(target, out, MODEL)
    frozen = (out / "run.json").read_bytes()
    before = (state.invokes, state.proposals, state.search_calls, state.holdout_calls)
    secret = "synthetic-private-index-credential"

    def fail(_project: Path, _groups: tuple[str, ...], _dest: Path) -> None:
        if returncode is None:
            raise FileNotFoundError(2, "missing dependency executable", "uv")
        raise subprocess.CalledProcessError(returncode, ["uv", "pip", "install"], stderr=secret)

    monkeypatch.setattr(_auto_cli, "populate_site_layer", fail)
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    assert refused.value.code == "new-cli-unavailable"
    message = str(refused.value)
    assert secret not in message
    assert "uv" not in message
    assert (state.invokes, state.proposals, state.search_calls, state.holdout_calls) == before
    assert (out / "run.json").read_bytes() == frozen
    assert not (out / "auto-cli").exists()

    if returncode is not None and returncode < 0:
        assert "interrupted" in message and "--objective quality" not in message
        return

    assert "pinned dependencies" in message and "--objective quality" in message and "fresh approval" in message

    if frozen_cli:
        assert "--edit prose" in message
        with pytest.raises(CodedError) as unusable:
            _ = run(target, out, MODEL, search=True, objective="quality")
        assert unusable.value.code == "helper-missing"
        assert (out / "run.json").read_bytes() == frozen
        return
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, objective="quality")
    assert asked.value.code == "budget-unapproved" and asked.value.data["objective"] == "quality"
    quality_approval = search_approval(target, out, MODEL, objective="quality")
    _ = run(target, out, MODEL, live=True, search=True, objective="quality", approve_budget=quality_approval,
            factory=state.factory)
    assert state.proposals > before[1] and not (out / "auto-cli").exists()
