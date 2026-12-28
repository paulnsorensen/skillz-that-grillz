"""Offer automatic fromargs setup only for an eligible edit and plan."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from default_token_support import read_record as _record, usage as _usage
from skillz_experiments._candidate import NEW_CLI
from skillz_experiments._cases import CodedError, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read
from claude_run import run
from skillz_experiments.run import Stop
from skillz_experiments.search import Edit
from test_journey_kinds import journeys, task_and_journey, tasks
from test_journey_progress import journey_expected
from test_run_search import MODEL, Provider, Search
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login")


@pytest.mark.ac("gh-875:AC-1")
@pytest.mark.parametrize("allow_helper", [False, True])
def test_fixed_step_opportunity_respects_edit_mode(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, allow_helper: bool) -> None:
    target, out = make_target(tmp_path, helper=True), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out, edit="prose+cli" if allow_helper else "prose")
    state = Search(target)
    state.extra = {"usage": _usage(50_000)}
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, live=True, edit="prose+cli" if allow_helper else "prose",
                approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == ("quality-then-tokens" if allow_helper else "quality")
    policy = mapping(asked.value.data["default_token_phase"])
    assert ("prefer an available fromargs command" if allow_helper else "no editable helper") in str(policy.get("reason"))
    assert _record(out)["edit"] == ("prose+cli" if allow_helper else "prose")


@pytest.mark.ac("gh-875:AC-1")
@pytest.mark.parametrize("edit", [None, "prose+cli"])
def test_fixed_step_without_project_offers_automatic_setup(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, edit: Edit | None) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out, edit=edit)
    state = Search(target)
    state.extra = {"usage": _usage(50_000)}
    _ = run(target, out, MODEL, live=True, edit=edit, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    assert not (out / "auto-cli").exists()
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, edit=edit)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == "quality-then-tokens"
    warnings = cast(list[str], asked.value.data["search_warnings"])
    assert any("below min_token_saving 0.03" in warning for warning in warnings)
    assert all(not (target / name).exists() for name in ("wedge.toml", "pyproject.toml", "uv.lock"))


@pytest.mark.ac("gh-875:AC-7")
def test_automatic_setup_refuses_a_parent_manifest_added_after_the_estimate(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(50_000)}
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True)
    assert asked.value.code == "budget-unapproved"
    estimate = mapping(asked.value.data["estimate"])
    assert "setup" in mapping(estimate["default_token_phase"])
    approval = estimate["calls"]
    assert isinstance(approval, int)

    _ = (target.parent / "wedge.toml").write_text("# added after the estimate\n")
    before = (state.search_calls, state.holdout_calls, state.invokes)
    frozen = (out / "run.json").read_bytes()
    with pytest.raises(CodedError, match="existing project or wedge configuration") as refused:
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    assert refused.value.code == "new-cli-unavailable"
    for prose_only in (True, False):
        with pytest.raises(Stop) as fresh:
            _ = run(target, out, MODEL, search=True, edit="prose" if prose_only else None,
                    objective=None if prose_only else "quality")
        assert fresh.value.code == "budget-unapproved"
        assert fresh.value.data["objective"] == "quality"
        assert "setup" not in mapping(mapping(fresh.value.data["estimate"]).get("default_token_phase", {}))
    assert (state.search_calls, state.holdout_calls, state.invokes) == before
    assert (out / "run.json").read_bytes() == frozen
    assert not (out / "auto-cli").exists()


@pytest.mark.ac("gh-875:AC-7")
@pytest.mark.parametrize("opt_out", ["prose", "quality", "search-prose"])
def test_automatic_setup_respects_prose_and_quality_choices(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, opt_out: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    check_automatic_setup_not_required(tmp_path, make_target, write_draft, approvals, opt_out, monkeypatch)


def check_automatic_setup_not_required(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, opt_out: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    lock = target / "uv.lock"
    if opt_out == "existing-lock":
        _ = lock.write_text("unrelated lock\n")
    _ = write_draft(out, families=6, per_family=2)
    edit: Edit | None = "prose" if opt_out == "prose" else None
    objective = "quality" if opt_out == "quality" else None
    case_hash, calls = approvals(target, out, edit=edit)
    state = Search(target)
    if opt_out != "missing-counts":
        state.extra = {"usage": _usage(50_000)}
    _ = run(target, out, MODEL, live=True, edit=edit, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    search_edit: Edit | None = "prose" if opt_out == "search-prose" else edit
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, objective=objective, edit=search_edit)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == "quality"
    assert NEW_CLI not in cast(list[str], _record(out)["editable"])
    assert not (out / "auto-cli").exists()
    invoke = Provider.invoke
    schemas: list[dict[str, object]] = []

    def capture(provider: Provider, prompt: str, *, holdout: bool = False,
                schema: dict[str, object] | None = None) -> dict[str, object]:
        if schema is not None and "Return complete component contents." in prompt:
            schemas.append(schema)
        return invoke(provider, prompt, holdout=holdout, schema=schema)

    monkeypatch.setattr(Provider, "invoke", capture)
    approval = mapping(asked.value.data["estimate"])["calls"]
    assert isinstance(approval, int)
    _ = run(target, out, MODEL, live=True, search=True, edit=search_edit, objective=objective,
            approve_budget=approval, factory=state.factory)
    assert _record(out)["edit"] == "prose"
    assert schemas and all(set(mapping(schema["properties"])) == {"SKILL.md", "@hypothesis", "@notes"} for schema in schemas)
    assert any("Improve only the supplied skill text components." in prompt for prompt in state.prompts)
    assert all("offload_sites" not in prompt for prompt in state.prompts)
    if opt_out == "existing-lock":
        assert lock.read_text() == "unrelated lock\n"


@pytest.mark.ac("gh-875:AC-2")
@pytest.mark.parametrize("measured", [False, True])
def test_explicit_quality_and_prose_cli_without_editable_helper_is_refused(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, measured: bool) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    record = out / "run.json"
    if measured:
        state.extra = {"usage": _usage(50_000)}
        _ = run(target, out, MODEL, live=True, edit="prose+cli", approve_cases=case_hash,
                approve_budget=calls, factory=state.factory)
    frozen = record.read_bytes() if measured else None
    before = state.invokes
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, live=True, search=True, edit="prose+cli", objective="quality",
                approve_cases=case_hash, approve_budget=None if measured else calls, factory=state.factory)
    assert refused.value.code == "helper-missing"
    assert state.invokes == before
    assert (record.read_bytes() if record.exists() else None) == frozen
    assert not (out / "auto-cli").exists()


@pytest.mark.ac("gh-875:AC-7")
@pytest.mark.parametrize(("mode", "explicit_cli"), [
    ("ordinary", False), ("multi-pass", False), ("nomination", False), ("journey", False),
    ("null", False), ("explicit", False), ("prose", False), ("multi-pass", True),
    ("nomination", True), ("journey", True), ("null", True), ("explicit", True),
])
def test_free_plan_only_offers_conditional_setup_for_eligible_plans(
        tmp_path: Path, make_target: Maker, capsys: pytest.CaptureFixture[str], mode: str,
        explicit_cli: bool) -> None:
    target = make_target(tmp_path)
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    task_and_journey(target)
    cases = tasks(6)
    flags = ["--kind", "task"]
    if mode in {"journey", "nomination"}:
        cases = journeys("journey", "j", families=7)
        for case in cases:
            case["expected"] = journey_expected()
        flags = ["--kind", "journey"]
    if mode == "nomination":
        flags += ["--nominate-on", "handoff"]
    elif mode == "multi-pass":
        flags += ["--multi-pass"]
    elif mode == "prose":
        flags += ["--edit", "prose"]
    elif mode in {"explicit", "null"}:
        path = target / "evals/autoimprove.json"
        _ = path.write_text(json.dumps(read(path) |
                                       {"statistics": {"min_token_saving": 0.03 if mode == "explicit" else None}}))
    draft = tmp_path / DRAFT_NAME
    _ = draft.write_text(json.dumps(cases))
    if explicit_cli:
        flags += ["--edit", "prose+cli"]
    status = main(["plan", "--target", str(target), "--draft", str(draft), *flags])
    preview = mapping(mapping(cast(object, json.loads(capsys.readouterr().out)))["preview"])
    if explicit_cli:
        assert status == 1
        assert mapping(preview["unavailable"])["edit"] == "helper-missing"
        return
    editable = preview["editable_files"]
    assert isinstance(editable, list) and "SKILL.md" in editable
    assert mapping(preview["offload"])["sites"]
    if mode == "ordinary":
        assert preview["automatic_cli_setup"] is True
        assert preview["automatic_cli_setup_condition"] == "complete positive seed token counts and separate search approval"
    else:
        assert "automatic_cli_setup" not in preview


@pytest.mark.ac("gh-875:AC-2")
def test_subset_cannot_pay_for_an_unusable_cli_baseline(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "\nSort the records by identifier.\n")
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, edit="prose+cli", val_policy="subset", search=True, live=True,
                approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    assert refused.value.code == "helper-missing"
    assert not (out / "run.json").exists()
    assert (state.search_calls, state.holdout_calls, state.invokes) == (0, 0, 0)
