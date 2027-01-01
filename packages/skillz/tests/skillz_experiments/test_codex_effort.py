"""A Codex role takes a reasoning effort: the argv, the catalog check, the run record, and the resume."""
from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._budget import Budget
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments._records import read
from skillz_experiments.evaluation import Reply
from skillz_experiments.gate import DEFAULT_STATISTICS
from skillz_experiments.harness import Configuration, Harness
from skillz_experiments.harness._codex import Codex
from claude_run import run
from skillz_experiments.run import Stop, compare
from skillz_experiments.run._export import summary
from skillz_experiments.run._open import freeze_compatibility
from skillz_experiments.run._session import Session
from test_journey import contract, journey_case

MODEL = "gpt-6.2-sol"
HIGH = 'model_reasoning_effort="high"'
CATALOG = {"models": [
    {"slug": MODEL, "supported_reasoning_levels": [{"effort": level} for level in ("low", "high", "ultra")]},
    {"slug": "gpt-6-luna", "supported_reasoning_levels": [{"effort": level} for level in ("low", "high", "later")]},
    {"slug": "no-levels"}]}
FAKE = """#!/usr/bin/python3
import json, sys, time
from pathlib import Path
here, argv = Path(__file__).parent, sys.argv[1:]
with (here / "calls.log").open("a") as log:
    _ = log.write(json.dumps(argv) + "\\n")
if argv == ["--version"]:
    print("codex-cli 0.180.0")
elif argv == ["debug", "models"]:
    print("WARNING: a notice on stderr", file=sys.stderr)
    if (here / "hang").exists():
        time.sleep(60)
    print((here / "catalog.json").read_text())
elif argv[0] == "exec":
    _ = Path(argv[argv.index("--output-last-message") + 1]).write_text("{}")
else:
    sys.exit(1)
"""


@pytest.fixture(autouse=True)
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a Codex on PATH that logs each argv, prints the catalog, and answers `exec`. Every sandbox probe fails."""
    if Path("/etc/codex/skills").exists():
        pytest.skip("admin skill roots stop the Codex transport")
    folder, host = tmp_path / "codex-bin", tmp_path / "codex-host"
    folder.mkdir()
    host.mkdir()
    _ = (host / "auth.json").write_text(json.dumps({"tokens": {"id_token": "t"}}))
    _ = (folder / "catalog.json").write_text(json.dumps(CATALOG))
    _ = (folder / "codex").write_text(FAKE)
    (folder / "codex").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CODEX_HOME", str(host))
    return folder


def _calls(fake: Path) -> list[list[str]]:
    log = fake / "calls.log"
    return [cast(list[str], json.loads(line)) for line in log.read_text().splitlines()] if log.exists() else []


def _roles(tmp_path: Path, **roles: dict[str, object]) -> Path:
    path = tmp_path / "harness.json"
    _ = path.write_text(json.dumps({"schema_version": 1, "adapter": "codex", "roles": roles}))
    return path


def _open(configuration: Configuration) -> Harness:
    return configuration.create(MODEL, Budget(10, 120, 0), lambda: None)


@pytest.mark.ac("codex-effort:AC-2")
def test_a_role_effort_reaches_the_exec_argv_of_that_role_only(tmp_path: Path, fake: Path) -> None:
    session = _open(Configuration.load(_roles(tmp_path, task={"effort": "high"}), MODEL))
    try:
        _ = session.transports["task"].invoke("hello")
        _ = session.transports["judge"].invoke("hello")
    finally:
        session.close()
    task, judge = (call for call in _calls(fake) if call[0] == "exec")
    assert task[task.index(HIGH) - 1] == "-c"
    assert "--ignore-user-config" in task and "--ignore-user-config" in judge
    assert not any("model_reasoning_effort" in part for part in judge)
    rest = [part for index, part in enumerate(task) if HIGH not in task[index:index + 2]]
    assert [part for part in rest if "/skillz-task-" not in part] == [part for part in judge if "/skillz-task-" not in part]


@pytest.mark.ac("codex-effort:AC-2")
def test_a_journey_gives_the_effort_to_the_app_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def converse(*_arguments: object, command: Callable[[Path], list[str]], **_options: object) -> dict[str, object]:
        seen.append(command(tmp_path / "workspace"))
        return {}

    monkeypatch.setattr("skillz_experiments.harness._codex_journey.converse", converse)
    case, candidate = journey_case(tmp_path, contract(), 1)
    for effort in ("high", None):
        transport = Codex(MODEL, Budget(10, 120, 0), lambda: None, effort=effort)
        try:
            _ = transport.converse("r", candidate, case, False, lambda _transcript: Reply("", True))
        finally:
            transport.close()
    assert seen[0][1] == "app-server" and seen[0][-2:] == ["-c", HIGH]
    assert seen[0][:-2] == seen[1]


@pytest.mark.ac("codex-effort:AC-3")
@pytest.mark.parametrize("model, effort, message", [
    ("gpt-6-luna", "ultra", "'gpt-6-luna' does not support effort 'ultra'; choose one of low, high$"),
    ("gpt-0", "high", "does not list the model 'gpt-0'")])
def test_an_effort_that_the_model_lacks_stops_the_preflight_before_any_model_call(
        tmp_path: Path, fake: Path, model: str, effort: str, message: str) -> None:
    session = _open(Configuration.load(_roles(tmp_path, judge={"effort": effort, "model": model}), model))
    try:
        with pytest.raises(CodedError, match=message) as caught:
            _ = session.transports["judge"].preflight()
    finally:
        session.close()
    assert caught.value.code == "effort-unsupported"
    assert _calls(fake) == [["--version"], ["debug", "models"]]


@pytest.mark.ac("codex-effort:AC-3")
@pytest.mark.parametrize("catalog", ["not json", "[]", '{"models": [{"slug": "gpt-6.2-sol"}]}', '{"models": null}'])
def test_an_unreadable_catalog_stops_an_effort_and_leaves_a_plain_role_alone(fake: Path, catalog: str) -> None:
    _ = (fake / "catalog.json").write_text(catalog)
    for effort, expected in (("high", "codex-catalog-unavailable"), (None, None)):
        transport = Codex(MODEL, Budget(10, 120, 0), lambda: None, effort=effort)
        try:
            with pytest.raises((CodedError, RuntimeError)) as caught:
                _ = transport.preflight()
        finally:
            transport.close()
        assert getattr(caught.value, "code", None) == expected
    assert _calls(fake).count(["debug", "models"]) == 1  # Without an effort, the preflight reads no catalog.


@pytest.mark.ac("codex-effort:AC-3")
@pytest.mark.parametrize("limit, seconds, code", [(0.5, 120, "codex-catalog-unavailable"), (30, 1, "budget-exhausted")])
def test_a_catalog_command_that_hangs_is_a_catalog_stop_unless_the_run_is_out_of_time(
        fake: Path, monkeypatch: pytest.MonkeyPatch, limit: float, seconds: float, code: str) -> None:
    _ = (fake / "hang").write_text("")
    monkeypatch.setattr("skillz_experiments.harness._codex_config.CATALOG_SECONDS", limit)
    transport = Codex(MODEL, Budget(10, seconds, 0), lambda: None, effort="high")
    try:
        with pytest.raises(CodedError) as caught:
            _ = transport.preflight()
    finally:
        transport.close()
    assert caught.value.code == code

@pytest.mark.usefixtures("host_login")
@pytest.mark.ac("codex-effort:AC-3")
def test_a_codex_role_is_checked_before_a_claude_role_makes_its_live_preflight_call(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    claude = tmp_path / "claude"
    _ = claude.write_text("#!/bin/sh\nexit 1\n")
    claude.chmod(0o755)
    path = _roles(tmp_path, task={"adapter": "claude", "command": [str(claude)]},
                  judge={"effort": "ultra", "model": "gpt-6-luna"})
    order: list[str] = []
    session = _open(Configuration.load(path, MODEL))
    for name, transport in session.transports.items():
        def preflight(name: str = name) -> dict[str, object]:
            order.append(name)
            return {}
        monkeypatch.setattr(transport, "preflight", preflight)
    try:
        _ = session.preflight()
    finally:
        session.close()
    assert order == ["reflection", "judge", "task"]


@pytest.mark.usefixtures("host_ready")
@pytest.mark.ac("codex-effort:AC-1")
@pytest.mark.ac("codex-effort:AC-4")
def test_the_cli_records_the_effort_of_each_role_and_a_resume_must_match_it(
        tmp_path: Path, make_target: Callable[..., Path], write_draft: Callable[..., list[str]],
        capsys: pytest.CaptureFixture[str], fake: Path) -> None:
    target, out = make_target(tmp_path / "source"), tmp_path / "run"
    _ = write_draft(out)

    def call(*extra: str) -> dict[str, object]:
        assert main(["run", "--target", str(target), "--out", str(out), "--model", MODEL, "--harness", "codex", "--edit", "prose", *extra]) == 1
        shown = capsys.readouterr()
        error = "".join(line for line in shown.err.splitlines(keepends=True) if not line.startswith("skillz-experiment:"))
        return cast(dict[str, object], (json.loads(shown.out) if shown.out else {}) | json.loads(error))

    case_hash = str(call("--effort", "high")["case_hash"])
    calls = str(cast(dict[str, int], call("--effort", "high", "--approve-cases", case_hash)["estimate"])["calls"])
    assert call("--effort", "high", "--approve-cases", case_hash, "--approve-budget", calls)["code"] == "live-required"
    assert read(out / "run.json")["harness_options"] == {"effort": "high"}
    changed = call("--effort", "low")
    assert changed["code"] == "run-config-differs" and "--effort" in str(changed)
    session = Session(out, MODEL, "codex", None, None, statistics=DEFAULT_STATISTICS)
    try:
        _ = cast(Harness, session.provider).transports["judge"].invoke("hello")
        report = summary(session.record)
    finally:
        session.provider.close()
    assert HIGH in _calls(fake)[-1]
    roles = cast(dict[str, dict[str, object]], report["harness"])
    assert {name: role["effort"] for name, role in roles.items()} == {"task": "high", "reflection": "high", "judge": "high"}


@pytest.mark.ac("codex-effort:AC-4")
def test_roles_that_differ_only_in_effort_are_another_environment(tmp_path: Path) -> None:
    def frozen(**roles: dict[str, object]) -> tuple[dict[str, object], Configuration]:
        configuration = Configuration.load(_roles(tmp_path, **roles), MODEL)
        record: dict[str, object] = {"contract_hash": "c", "edit": "prose", "repeats": 3, "statistics": {},
                                     "validation_policy": {}, "val_policy": "full", "judge_model": MODEL}
        freeze_compatibility(record, [], contract(), configuration)
        return record, configuration

    plain, base = frozen()
    task, tuned = frozen(task={"effort": "high"})
    judge, _ = frozen(judge={"effort": "high"})
    every, _ = frozen(task={"effort": "high"}, reflection={"effort": "high"}, judge={"effort": "high"})
    assert compare(plain, judge) == ("role_efforts",)
    assert compare(plain, every) == ("harness_options",)
    assert compare(plain, task) == ("harness_options", "role_efforts")
    assert compare(task, every) == ("role_efforts",)
    assert base.identity()["task"] != tuned.identity()["task"]
    assert "effort" not in cast(dict[str, object], base.identity()["task"])


@pytest.mark.ac("codex-effort:AC-3")
@pytest.mark.ac("codex-effort:AC-5")
@pytest.mark.parametrize("options, message", [
    ({"sandbox_read": ["/opt"]}, "^--sandbox-read and --sandbox-seconds apply only to --harness claude$"),
    ({"sandbox_seconds": 30, "effort": "high"}, "^--sandbox-read and --sandbox-seconds apply only to --harness claude$"),
    ({"effort": "turbo"}, "^effort must be one of low, medium, high, xhigh, max, ultra, persistent$")])
def test_the_codex_harness_refuses_a_sandbox_option_or_an_unknown_effort(
        tmp_path: Path, make_target: Callable[..., Path], options: dict[str, object], message: str) -> None:
    out = tmp_path / "run"
    with pytest.raises(ValueError, match=message):
        _ = run(make_target(tmp_path / "source"), out, MODEL, adapter="codex", **options)  # pyright: ignore[reportArgumentType]
    assert not out.exists()


@pytest.mark.ac("codex-effort:AC-3")
def test_the_claude_harness_refuses_a_codex_only_effort(tmp_path: Path, make_target: Callable[..., Path]) -> None:
    with pytest.raises(ValueError, match="^effort must be one of low, medium, high, xhigh, max$") as caught:
        _ = run(make_target(tmp_path / "source"), tmp_path / "run", "m", effort="ultra")
    assert not isinstance(caught.value, Stop)
