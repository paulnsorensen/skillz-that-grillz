"""The free host checks: one pass, no model call, before the first question."""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

import pytest

from in_process_claude import in_process_claude
from skillz_experiments._records import read, write
from skillz_experiments.run import _run
from skillz_experiments.harness import Configuration, _codex, _doctor
from skillz_experiments.harness._claude import _sandbox, _transport
from skillz_experiments.harness._claude._transport import ClaudeCode
from skillz_experiments._cli import main
from skillz_experiments._budget import Budget
from skillz_experiments._cases import CodedError
from claude_run import run
from skillz_experiments.run import Stop

FAKE = Path(__file__).parent / "fixtures/fake_claude.py"
REAL_SANDBOX = ClaudeCode.sandbox
pytestmark = pytest.mark.usefixtures("host_login")


@pytest.fixture
def host_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], Path]:
    """Put only a fake `claude` and a stub `bwrap` on PATH, and stand in for the sandbox probe."""
    directory = tmp_path / "host-bin"
    directory.mkdir()
    bwrap = directory / "bwrap"
    _ = bwrap.write_text("#!/bin/sh\nexit 0\n")
    bwrap.chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}:/usr/bin:/bin")
    monkeypatch.setattr(_sandbox, "LIVE_TOOLS", (sys.executable,))

    def sandbox(self: ClaudeCode, workspace: Path, argv: list[str], seconds: int | None = None) -> tuple[int, str, str]:
        del self, workspace, argv, seconds
        return 0, "isolation-ok\n", ""
    monkeypatch.setattr(ClaudeCode, "sandbox", sandbox)

    def install(mode: str) -> Path:
        executable = directory / "claude"
        _ = shutil.copyfile(FAKE, executable)
        executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
        _ = executable.with_name("claude.mode").write_text(mode)
        return executable
    return install


def rows(report: dict[str, object]) -> dict[str, dict[str, object]]:
    return {cast(str, row["check"]): row for row in cast(list[dict[str, object]], report["checks"])}


def test_a_ready_host_passes_with_no_model_call(host_bin: Callable[[str], Path]) -> None:
    executable = host_bin("ok")
    report = _doctor.doctor("claude")
    checks = rows(report)
    assert report["ok"] is True and report["live_calls"] == 0
    assert checks["sandbox-probe"]["status"] == "pass" and checks["skill-inventory"]["status"] == "pass"
    assert checks["live-isolation"]["status"] == "needs-live"
    logged = [cast(dict[str, object], json.loads(line))["argv"]
              for line in executable.with_name("claude.log").read_text().splitlines()]
    assert logged == [["--version"]]
    assert executable.with_name("claude.inventory.log").exists()


def test_a_claude_alias_outside_mise_is_not_reinterpreted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    alias = tmp_path / "claude"
    alias.symlink_to(sys.executable)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert Configuration.single("claude", "test").roles["task"].command == (str(alias),)


def _mise_shim(name: str, body: str, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Mise selects a tool at the host boundary, not in the CLI's private HOME."""
    data = Path.home() / "mise data"
    shim = data / "shims" / name
    shim.parent.mkdir(parents=True)
    mise = data / "mise"
    _ = mise.write_text(f"""#!/bin/sh
[ "$1 $2" = "which {name}" ] && [ "$PWD" = "$HOME" ] || exit 2
[ "$MISE_OFFLINE" = 1 ] && [ "$MISE_AUTO_INSTALL" = 0 ] && [ -z "$MODEL_SECRET" ] || exit 3
{body}
""")
    mise.chmod(0o755)
    shim.symlink_to(mise)
    monkeypatch.setenv("MISE_DATA_DIR", str(data))
    monkeypatch.setenv("MODEL_SECRET", "do-not-pass")
    monkeypatch.setenv("PATH", f"{shim.parent}:{os.environ['PATH']}")
    return shim


@pytest.mark.parametrize("name", ["claude", "codex"])
def test_mise_finds_the_install_through_a_linked_parent(
        name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shim = _mise_shim(name, f'echo "{sys.executable}"', monkeypatch)
    link = tmp_path / "linked data"
    link.symlink_to(shim.parent.parent, target_is_directory=True)
    monkeypatch.setenv("PATH", str(link / "shims"))
    assert Configuration.single(name, "test", target=tmp_path / "candidate").roles["task"].command == (sys.executable,)


def test_a_candidate_judge_command_stops_before_looking_up_the_task_cli(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lookup = tmp_path / "lookup"
    _ = _mise_shim("claude", f'echo checked > "{lookup}"\nexit 1', monkeypatch)
    target = tmp_path / "skill"
    target.mkdir()
    judge = target / "judge"
    _ = judge.write_text("#!/bin/sh\nexit 1\n")
    judge.chmod(0o755)
    config = tmp_path / "roles.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "claude",
                                      "roles": {"judge": {"command": [str(judge)]}}}))
    with pytest.raises(ValueError, match="outside the candidate"):
        _ = Configuration.load(config, "test", target=target)
    assert not lookup.exists()


def test_a_fresh_run_keeps_the_doctor_report_when_the_cli_is_missing(
        tmp_path: Path, make_target: Callable[..., Path], monkeypatch: pytest.MonkeyPatch) -> None:
    target = make_target(tmp_path / "source")
    monkeypatch.setattr(_run, "host_report", _doctor.host_report)
    monkeypatch.setenv("PATH", str(tmp_path / "missing"))
    with pytest.raises(Stop) as stopped:
        _ = run(target, tmp_path / "out", "test", live=False)
    assert stopped.value.code == "host-not-ready"
    assert rows(stopped.value.data)["claude"]["status"] == "fail"
    assert stopped.value.data["live_calls"] == 0


@pytest.mark.parametrize("name", ["claude", "codex"])
@pytest.mark.parametrize(("entry", "inside"), [
    ("configured", "manager"), ("configured", "config"), ("configured", "cli"),
    ("builtin", "manager"), ("builtin", "cli"), ("draft", "manager"),
])
def test_run_checks_the_candidate_before_and_after_mise(
        name: str, entry: str, inside: str, make_target: Callable[..., Path], write_draft: Callable[..., list[str]],
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(_run, "host_report", _doctor.host_report)
    target = make_target(tmp_path / "source")
    lookup, launch = tmp_path / "lookup", tmp_path / "launch"
    cli = (target if inside == "cli" else tmp_path) / name
    _ = cli.write_text(f'#!/bin/sh\necho launched > "{launch}"\nexit 1\n')
    cli.chmod(0o755)
    shim = _mise_shim(name, f'echo checked > "{lookup}"\necho "{cli}"', monkeypatch)
    if inside == "manager":
        manager = shim.resolve()
        moved = manager.rename(target / "mise")
        manager.symlink_to(moved)
    out = tmp_path / "run"
    args = ["--harness", name]
    if entry == "configured":
        config = (target if inside == "config" else tmp_path) / "roles.json"
        _ = config.write_text(json.dumps({"schema_version": 1, "adapter": name}))
        args = ["--harness-config", str(config)]
    elif entry == "draft":
        _ = write_draft(out)
    code = main(["run", "--target", str(target), "--out", str(out), "--model", "offline", "--no-live",
                 "--edit", "prose", *args])
    assert lookup.exists() is (inside == "cli")
    assert not launch.exists()
    assert code != 0 and "outside the candidate" in json.loads(capsys.readouterr().err)["error"]
    assert not (out / "run.json").exists()
    if entry == "configured":
        assert not out.exists()


def test_configured_codex_does_not_select_a_file_beside_the_config(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "roles.json"
    _ = config.write_text('{"schema_version":1,"adapter":"codex"}')
    (tmp_path / "codex").symlink_to(sys.executable)
    monkeypatch.setenv("PATH", str(tmp_path / "missing"))
    with pytest.raises(CodedError, match="not on PATH"):
        _ = Configuration.load(config, "test")


def test_mise_with_a_missing_interpreter_fails_as_a_host_check(monkeypatch: pytest.MonkeyPatch) -> None:
    shim = _mise_shim("claude", "exit 0", monkeypatch)
    _ = shim.resolve().write_text("#!/missing/mise-interpreter\n")
    report = _doctor.doctor("claude")
    assert not report["ok"] and report["live_calls"] == 0
    assert "mise which claude" in str(rows(report)["claude"]["detail"])


def test_claude_mise_shim_uses_the_install_for_version_and_private_inventory(
        host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    cli = host_bin("ok")
    shim = _mise_shim("claude", f'echo "{cli}"', monkeypatch)
    report = _doctor.doctor("claude", str(shim))
    assert report["ok"] is True and report["live_calls"] == 0
    assert rows(report)["skill-inventory"]["status"] == "pass"
    assert cli.with_name("claude.log").is_file() and cli.with_name("claude.inventory.log").is_file()


@pytest.mark.parametrize("configured", [False, True])
def test_codex_mise_shim_still_rejects_an_old_installed_version(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configured: bool) -> None:
    cli = tmp_path / "codex"
    _ = cli.write_text("#!/bin/sh\necho 'codex-cli 0.100.0'\n")
    cli.chmod(0o755)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    _ = (tmp_path / "auth.json").write_text('{"tokens":{"id_token":"test"}}')
    _ = _mise_shim("codex", f'echo "{cli}"', monkeypatch)
    if configured:
        config = tmp_path / "roles.json"
        _ = config.write_text('{"schema_version":1,"adapter":"codex"}')
        selection = Configuration.load(config, "test", target=tmp_path / "candidate")
        monkeypatch.setenv("PATH", str(tmp_path / "missing"))
        report = _doctor.host_report(selection.host_selections())
    else:
        report = _doctor.doctor("codex")
    assert not report["ok"] and report["live_calls"] == 0
    assert "unsupported Codex version 'codex-cli 0.100.0'" in str(rows(report)["codex-preflight"]["detail"])


@pytest.mark.parametrize("name", ["claude", "codex"])
def test_mise_role_fingerprints_and_launches_the_same_install(
        name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cli = tmp_path / name
    _ = cli.write_text("#!/bin/sh\nexit 0\n")
    cli.chmod(0o755)
    shim = _mise_shim(name, f'echo "{cli}"', monkeypatch)
    assert Configuration.command([name], "test").roles["task"].command == (str(shim),)
    config = Configuration.single(name, "test", target=tmp_path / "candidate")
    role = config.roles["task"]
    assert role.command == (str(cli),)
    before = role.fingerprint()
    _ = cli.write_text("#!/bin/sh\nexit 1\n")
    assert role.fingerprint() != before
    with pytest.raises(ValueError, match="outside the candidate"):
        config.check_boundary(tmp_path)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    transport = role.create(Budget(1, 120, 0), lambda: None)
    try:
        assert isinstance(transport, (ClaudeCode, _codex.Codex)) and transport.executable == cli
    finally:
        transport.close()


@pytest.mark.parametrize(("name", "body"), [
    ("claude", "echo relative"), ("claude", "echo /bin/sh; echo /bin/false"),
    ("claude", "echo /bin/sh; exit 1"), ("codex", "echo /absent-cli"),
    ("codex", 'echo "$MISE_DATA_DIR/shims/codex"'), ("codex", "echo /bin"),
])
def test_broken_mise_lookup_stops_without_a_fallback(
        name: str, body: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _ = _mise_shim(name, body, monkeypatch)
    with pytest.raises(CodedError, match=f"mise which {name}"):
        _ = Configuration.single(name, "test", target=tmp_path / "candidate")
    report = _doctor.doctor(name)
    assert not report["ok"] and report["live_calls"] == 0
    assert f"mise which {name}" in str(rows(report)[name]["detail"])


@pytest.mark.parametrize("name", ["claude", "codex"])
@pytest.mark.parametrize("source", ["single", "file"])
def test_python_run_checks_every_launcher_before_mise(
        name: str, source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        make_target: Callable[..., Path]) -> None:
    target = make_target(tmp_path / "source")
    lookup = tmp_path / "lookup"
    shim = _mise_shim(name, f'echo checked > "{lookup}"\necho "{sys.executable}"', monkeypatch)
    manager = shim.resolve()
    moved = manager.rename(target / "mise")
    manager.symlink_to(moved)
    roles = tmp_path / "roles.json"
    _ = roles.write_text(json.dumps({"schema_version": 1, "adapter": name}))
    config = Configuration.single(name, "test") if source == "single" else Configuration.load(roles, "test")
    assert not lookup.exists()
    with pytest.raises(ValueError, match="outside the candidate"):
        _ = run(target, tmp_path / "out", "test", configuration=config)
    assert not lookup.exists()


@pytest.mark.parametrize("name", ["claude", "codex"])
def test_uninstalled_mise_cli_reports_a_free_host_failure(
        name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_target: Callable[..., Path],
        write_draft: Callable[..., list[str]]) -> None:
    target, out = make_target(tmp_path / "source"), tmp_path / "out"
    monkeypatch.setattr(_run, "host_report", _doctor.host_report)
    lookup = tmp_path / "lookup"
    _ = _mise_shim(name, f'echo checked >> "{lookup}"\nexit 1', monkeypatch)
    for attempt in (1, 2):
        if attempt == 2:
            _ = write_draft(out)
        with pytest.raises(Stop) as stopped:
            _ = run(target, out, "test", adapter=name)
        report = stopped.value.data
        assert stopped.value.code == "host-not-ready" and report["live_calls"] == 0
        failure = rows(report)[name]
        assert failure["status"] == "fail" and f"mise which {name}" in str(failure["detail"]) and failure["fix"]
        assert lookup.read_text().splitlines() == ["checked"] * attempt
        assert not (out / "run.json").exists()


@pytest.mark.usefixtures("host_bin", "claude_in_process", "headroom_off")
def test_standalone_preflight_tracks_the_install_not_the_shim(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    cli = in_process_claude(tmp_path)
    monkeypatch.setenv("PATH", f"{cli.parent}{os.pathsep}{os.environ['PATH']}")
    args = ["self-test", "--preflight-only", "--harness", "claude", "--model", "local-test"]
    assert main(args) == 0
    expected = cast(dict[str, object], json.loads(capsys.readouterr().out))["reuse_keys"]
    lookup = tmp_path / "lookup"
    _ = _mise_shim("claude", f'echo checked >> "{lookup}"\necho "{cli}"', monkeypatch)
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["reuse_keys"] == expected
    assert lookup.read_text().splitlines() == ["checked"]


def test_an_interrupted_run_reports_the_stop_without_mise(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_target: Callable[..., Path],
        write_draft: Callable[..., list[str]], approvals: Callable[..., tuple[str, int]],
        capsys: pytest.CaptureFixture[str]) -> None:
    target = make_target(tmp_path / "source")
    out = tmp_path / "run"
    _ = write_draft(out)
    roles = tmp_path / "roles.json"
    _ = roles.write_text('{"schema_version":1,"adapter":"claude"}')
    config = Configuration.load(roles, "local-test")
    case_hash, calls = approvals(target, out, configuration=config)
    with pytest.raises(Stop) as prepared:
        _ = run(target, out, "local-test", adapter="config", configuration=config, edit="prose",
                approve_cases=case_hash, approve_budget=calls)
    assert prepared.value.code == "live-required"
    path = out / "run.json"
    write(path, read(path) | {"failure_code": "credential-changed"})
    lookup = tmp_path / "lookup"
    _ = _mise_shim("claude", f'echo checked > "{lookup}"\nexit 1', monkeypatch)
    for config_path in (roles, tmp_path / "missing.json"):
        code = main(["run", "--target", str(target), "--out", str(out), "--model", "local-test",
                     "--harness-config", str(config_path), "--no-live"])
        assert code != 0 and json.loads(capsys.readouterr().err)["code"] == "run-terminated"
    assert not lookup.exists()


def test_identity_hashes_one_cli_once_but_rechecks_its_contents(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cli = tmp_path / "claude"
    _ = cli.write_text("#!/bin/sh\nexit 0\n")
    cli.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    config = Configuration.split("claude", "task", "judge")
    reads: list[Path] = []
    original = Path.read_bytes

    def measured(path: Path) -> bytes:
        reads.append(path)
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", measured)
    before = config.identity()
    _ = cli.write_text("#!/bin/sh\nexit 1\n")
    assert config.identity() != before and reads == [cli, cli]


@pytest.mark.usefixtures("host_bin", "claude_in_process", "headroom_off")
def test_a_fresh_session_uses_the_checked_install_and_summary_needs_no_cli(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_target: Callable[..., Path],
        write_draft: Callable[..., list[str]], approvals: Callable[..., tuple[str, int]],
        capsys: pytest.CaptureFixture[str]) -> None:
    cli = in_process_claude(tmp_path)
    target, out = make_target(tmp_path / "source"), tmp_path / "out"
    _ = write_draft(out)
    lookup = tmp_path / "lookup"
    _ = _mise_shim("claude", f'echo checked >> "{lookup}"\necho "{cli}"', monkeypatch)
    case_hash, calls = approvals(target, out)
    before = lookup.read_text()
    baseline = run(target, out, "local-test", approve_cases=case_hash, approve_budget=calls, live=True)
    assert baseline["search"] == "not-run"
    assert lookup.read_text() == before + "checked\n"
    assert read(out / "run.json")["adapter"] == "claude"
    roles = tmp_path / "roles.json"
    _ = roles.write_text('{"schema_version":1,"adapter":"claude"}')
    code = main(["run", "--target", str(target), "--out", str(out), "--model", "local-test",
                 "--harness-config", str(roles), "--no-live"])
    assert code == 0 and json.loads(capsys.readouterr().out)["search"] == "not-run"
    assert lookup.read_text() == before + "checked\n"

def _ordered(report: dict[str, object]) -> list[tuple[str, str]]:
    return [(cast(str, row["check"]), cast(str, row["status"])) for row in cast(list[dict[str, object]], report["checks"])]


def test_the_claude_doctor_keeps_the_layer_1_rows_in_order(
        host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(_transport, "nested_userns_blocked", lambda: False)
    assert _ordered(_doctor.doctor("claude")) == [
        ("claude", "pass"), ("tool:bwrap", "pass"), (f"tool:{sys.executable}", "pass"), ("apparmor", "info"),
        ("login", "pass"), ("credential", "pass"), ("sandbox-probe", "pass"), ("skill-inventory", "pass"),
        ("live-isolation", "needs-live")]


def test_an_account_skill_is_reported_as_turned_off(host_bin: Callable[[str], Path]) -> None:
    _ = host_bin("account-skill")
    report = _doctor.doctor("claude")
    assert report["ok"] is True
    assert "turned off ['anthropic-skills:pdf']" in cast(str, rows(report)["skill-inventory"]["detail"])


def test_a_skill_that_cannot_be_turned_off_fails_the_host(host_bin: Callable[[str], Path]) -> None:
    _ = host_bin("plugin-skill")
    report = _doctor.doctor("claude")
    row = rows(report)["skill-inventory"]
    assert report["ok"] is False and row["status"] == "fail" and "plug:tool" in cast(str, row["detail"]) and row["fix"]


def test_every_independent_problem_is_reported_in_one_pass(
        host_bin: Callable[[str], Path], host_login: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(_sandbox, "SANDBOX_HELPERS", ("socat-missing-for-test",))
    monkeypatch.setattr(_sandbox, "LIVE_TOOLS", ("/nonexistent/curl",))
    host_login.unlink()
    report = _doctor.doctor("claude")
    failed = {name for name, row in rows(report).items() if row["status"] == "fail"}
    assert report["ok"] is False
    assert failed == {"tool:socat-missing-for-test", "tool:/nonexistent/curl", "login", "credential"}
    assert all(rows(report)[name].get("fix") for name in failed)


def test_a_missing_tool_does_not_hide_the_skill_inventory(
        host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(_sandbox, "SANDBOX_HELPERS", ("socat-missing-for-test",))
    checks = rows(_doctor.doctor("claude"))
    assert checks["tool:socat-missing-for-test"]["status"] == "fail"
    assert checks["skill-inventory"]["status"] == "pass" and "sandbox-probe" not in checks


@pytest.mark.ac("gh-332:AC-1")
def test_a_tool_row_detail_says_whether_the_tool_was_found(
        host_bin: Callable[[str], Path], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(_sandbox, "SANDBOX_HELPERS", ("socat-missing-for-test",))
    monkeypatch.setattr(_sandbox, "LIVE_TOOLS", (sys.executable, "/nonexistent/curl"))
    assert main(["doctor", "--harness", "claude"]) == 0
    report = cast(dict[str, object], json.loads(capsys.readouterr().out))
    checks = rows(report)
    assert report["ok"] is False
    assert checks["tool:bwrap"]["status"] == "pass" and checks["tool:bwrap"]["detail"] == "`bwrap` found"
    assert checks[f"tool:{sys.executable}"]["detail"] == f"`{sys.executable}` found"
    assert checks["tool:socat-missing-for-test"]["status"] == "fail"
    assert checks["tool:socat-missing-for-test"]["detail"] == "`socat-missing-for-test` not found on PATH"
    assert checks["tool:/nonexistent/curl"]["status"] == "fail"
    assert checks["tool:/nonexistent/curl"]["detail"] == "`/nonexistent/curl` not found"


def test_a_failed_probe_names_its_fix_and_leaves_the_inventory_row(
        host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")

    def leaking(self: ClaudeCode, workspace: Path, argv: list[str], seconds: int | None = None) -> tuple[int, str, str]:
        del self, workspace, argv, seconds
        return 0, "leaked\n", ""
    monkeypatch.setattr(ClaudeCode, "sandbox", leaking)
    checks = rows(_doctor.doctor("claude"))
    assert checks["sandbox-probe"]["status"] == "fail" and checks["sandbox-probe"]["fix"]
    assert checks["skill-inventory"]["status"] == "pass"


# The stderr of bwrap 0.13 when the kernel or an outer sandbox refuses a new user namespace (#582).
USERNS_STDERR = ("bwrap: No permissions to create a new namespace, likely because the kernel does not allow "
                 "non-privileged user namespaces.")
FULL_RANGE = "         0          0 4294967295\n"


@pytest.mark.usefixtures("merged_runtime")
@pytest.mark.parametrize(("uid_map", "limit", "apparmor", "case"), [
    pytest.param("         0       1000          1\n", "0\n", None, "nested",
                 marks=pytest.mark.ac("gh-582:AC-1"), id="nested-sandbox"),
    pytest.param("         0       1000          1\n", "243190\n", None, "nested",
                 marks=pytest.mark.ac("gh-582:AC-1"), id="nested-userns-only"),
    pytest.param(FULL_RANGE, "0\n", "1\n", "nested", marks=pytest.mark.ac("gh-582:AC-1"), id="zero-limit"),
    pytest.param(FULL_RANGE, "243190\n", "1\n", "apparmor", marks=pytest.mark.ac("gh-582:AC-2"), id="ubuntu-restricted"),
    pytest.param(FULL_RANGE, "243190\n", "0\n", "other", marks=pytest.mark.ac("gh-582:AC-3"), id="apparmor-off"),
    pytest.param(FULL_RANGE, "243190\n", None, "other", marks=pytest.mark.ac("gh-582:AC-3"), id="no-apparmor"),
    pytest.param(None, None, None, "other", marks=pytest.mark.ac("gh-582:AC-3"), id="unreadable-proc"),
])
def test_a_userns_probe_failure_names_the_fix_for_the_proc_state(
        host_bin: Callable[[str], Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        uid_map: str | None, limit: str | None, apparmor: str | None, case: str) -> None:
    _ = host_bin("ok")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(ClaudeCode, "sandbox", REAL_SANDBOX)

    def refused(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 1, "", USERNS_STDERR)
    monkeypatch.setattr(_transport, "sandboxed", refused)
    proc = tmp_path / "proc"
    files = {"self/uid_map": uid_map, "sys/user/max_user_namespaces": limit,
             "sys/kernel/apparmor_restrict_unprivileged_userns": apparmor}
    for relative, text in files.items():
        if text is not None:
            (proc / relative).parent.mkdir(parents=True, exist_ok=True)
            _ = (proc / relative).write_text(text)
    monkeypatch.setattr(_sandbox, "PROC", proc)
    row = rows(_doctor.doctor("claude"))["sandbox-probe"]
    fix = cast(str, row["fix"])
    assert row["status"] == "fail" and "No permissions to create a new namespace" in cast(str, row["detail"])
    for phrase in ("another sandbox", "a normal shell", "sandbox.excludedCommands"):
        assert (phrase in fix) == (case == "nested")
    assert ("apparmor" in fix.lower()) == (case == "apparmor")
    if case == "other":
        assert fix == ("allow unprivileged user namespaces for bwrap; check `/proc/sys/user/max_user_namespaces` and any "
                       "distribution setting such as `kernel.unprivileged_userns_clone`")
    if case == "apparmor":
        assert fix.startswith("add an AppArmor profile for `/usr/bin/bwrap`")
        assert fix.index("userns,") < fix.index("sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0")


def test_a_credential_notice_at_close_is_info_and_another_close_error_fails_with_a_fix(
        host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")

    def closing(code: str) -> Callable[[ClaudeCode], None]:
        def close(self: ClaudeCode) -> None:
            del self
            raise CodedError(code, "the login changed")
        return close
    monkeypatch.setattr(ClaudeCode, "close", closing("credential-refreshed"))
    notice = _doctor.doctor("claude")
    monkeypatch.setattr(ClaudeCode, "close", closing("credential-changed"))
    broken = _doctor.doctor("claude")
    assert notice["ok"] is True and rows(notice)["login-close"]["status"] == "info"
    assert broken["ok"] is False and rows(broken)["login-close"]["fix"]


def test_a_setup_error_that_is_not_coded_is_labelled_claude_setup(
        host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")

    def broken(*args: object, **kwargs: object) -> ClaudeCode:
        del args, kwargs
        raise OSError("no space left")
    monkeypatch.setattr(_transport, "ClaudeCode", broken)
    report = _doctor.doctor("claude")
    row = rows(report)["claude-setup"]
    assert report["ok"] is False and row["status"] == "fail" and "TMPDIR" in cast(str, row["fix"])
    assert "login" not in rows(report)


def test_the_credential_row_names_the_subscription_login_and_needs_no_api_key(
        host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")  # macOS reads the Keychain, which holds no login file to link
    report = _doctor.doctor("claude")
    assert report["ok"] is True
    assert rows(report)["credential"]["status"] == "pass" and rows(report)["credential"]["detail"] == "subscription login"


def test_a_missing_login_reports_the_credential_kind_missing(
        host_bin: Callable[[str], Path], host_login: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-login")
    host_login.unlink()
    row = rows(_doctor.doctor("claude"))["credential"]
    assert row["status"] == "fail" and row["detail"] == "missing" and row["fix"]


@pytest.mark.parametrize("kind, ok", [("subscription login", True), ("missing", False)])
def test_the_codex_doctor_reports_the_credential_kind(monkeypatch: pytest.MonkeyPatch, kind: str, ok: bool) -> None:
    class FakeCodex:
        credential_kind: str = kind

        def __init__(self, *args: object) -> None:
            del args

        def preflight(self) -> dict[str, object]:
            return {}

        def close(self) -> None:
            pass
    monkeypatch.setattr(_codex, "Codex", FakeCodex)
    report = _doctor.doctor("codex")
    assert report["ok"] is ok and rows(report)["credential"]["detail"] == kind
    assert _ordered(report) == [("codex-preflight", "pass"), ("credential", "pass" if ok else "fail")]


def test_the_doctor_accepts_no_isolation_option(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["doctor", "--isolation", "claude"]) != 0
    assert "isolation" in capsys.readouterr().err


def test_a_missing_claude_executable_fails_with_its_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    report = _doctor.doctor("claude")
    assert report["ok"] is False and rows(report)["claude"]["fix"]


def test_a_blocked_nested_namespace_is_explained(host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> None:
    _ = host_bin("ok")
    monkeypatch.setattr(_transport, "nested_userns_blocked", lambda: True)
    report = _doctor.doctor("claude")
    assert report["ok"] is True
    assert "allowAllUnixSockets" in cast(str, rows(report)["nested-namespace"]["detail"])


def test_a_failed_host_check_stops_a_fresh_run_before_cases_missing(
        tmp_path: Path, make_target: Callable[..., Path], monkeypatch: pytest.MonkeyPatch) -> None:
    report: dict[str, object] = {"ok": False, "harness": "claude", "checks": [{"check": "login", "status": "fail", "detail": "x"}],
              "live_calls": 0}
    asked: list[str] = []

    def failing(selections: Sequence[tuple[str, str | None]], *, target: Path) -> dict[str, object]:
        assert target.is_dir()
        asked.extend(harness for harness, _ in selections)
        return report
    monkeypatch.setattr(_run, "host_report", failing)
    with pytest.raises(Stop) as stopped:
        _ = run(make_target(tmp_path), tmp_path / "out", "m", live=True)
    assert stopped.value.code == "host-not-ready"
    assert stopped.value.data["checks"] == report["checks"]
    assert asked == ["claude"]

def test_a_ready_host_reaches_cases_missing_with_the_report(
        tmp_path: Path, make_target: Callable[..., Path]) -> None:
    with pytest.raises(Stop) as stopped:
        _ = run(make_target(tmp_path), tmp_path / "out", "m", live=True)
    assert stopped.value.code == "cases-missing"
    assert cast(dict[str, object], stopped.value.data["doctor"])["ok"] is True


def test_the_doctor_command_prints_the_report(host_bin: Callable[[str], Path], capsys: pytest.CaptureFixture[str]) -> None:
    _ = host_bin("ok")
    assert main(["doctor", "--harness", "claude"]) == 0
    report = cast(dict[str, object], json.loads(capsys.readouterr().out))
    assert report["ok"] is True and report["live_calls"] == 0


def test_a_claude_credential_is_unverified_when_the_login_has_no_file() -> None:
    transport = object.__new__(ClaudeCode)
    transport.credential = None
    assert transport.credential_kind == "unverified (macOS Keychain)"


def test_a_missing_claude_executable_still_reports_the_credential_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")
    row = rows(_doctor.doctor("claude"))["credential"]
    assert row["detail"] == "subscription login" and row["status"] == "pass"


@pytest.mark.parametrize("failure", ["setup", "preflight"])
def test_an_early_codex_failure_still_reports_the_credential_kind(monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    class BrokenCodex:
        credential_kind: str = "api key"

        def __init__(self, *args: object) -> None:
            del args
            if failure == "setup":
                raise OSError("no codex")

        def preflight(self) -> dict[str, object]:
            raise CodedError("login-missing", "no login")

        def close(self) -> None:
            pass
    monkeypatch.setattr(_codex, "Codex", BrokenCodex)
    def api_key(home: Path) -> str:
        del home
        return "api key"
    monkeypatch.setattr(_codex, "credential_kind", api_key)
    report = _doctor.doctor("codex")
    row = rows(report)["credential"]
    assert report["ok"] is False and str(row["detail"]).startswith("api key") and row["status"] == "info"


def test_a_mixed_claude_and_codex_selection_gives_one_flat_prefixed_checks_list(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(harness: str, executable: str | None = None) -> dict[str, object]:
        del executable
        return {"ok": harness == "claude", "harness": harness, "live_calls": 0,
                "checks": [{"check": "credential", "status": "pass" if harness == "claude" else "fail", "detail": harness}]}
    monkeypatch.setattr(_doctor, "doctor", fake)
    report = _doctor.host_report([("claude", "/bin/claude"), ("codex", None)])
    assert report["ok"] is False and report["harness"] == "claude+codex"
    assert [row["check"] for row in cast(list[dict[str, object]], report["checks"])] == ["claude:credential", "codex:credential"]
    assert "reports" not in report


def test_two_claude_executables_prefix_their_checks_with_the_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(harness: str, executable: str | None = None) -> dict[str, object]:
        del harness, executable
        return {"ok": True, "harness": "claude", "live_calls": 0, "checks": [{"check": "claude", "status": "pass", "detail": "v"}]}
    monkeypatch.setattr(_doctor, "doctor", fake)
    report = _doctor.host_report([("claude", "/a/claude"), ("claude", "/b/claude")])
    assert [row["check"] for row in cast(list[dict[str, object]], report["checks"])] == [
        "claude(/a/claude):claude", "claude(/b/claude):claude"]


@pytest.mark.ac("gh-295:AC-5")
def test_a_broken_claude_shim_fails_the_claude_row_through_the_run_executable_and_environment(
        host_bin: Callable[[str], Path]) -> None:
    executable = host_bin("version-broken")
    report = _doctor.doctor("claude")
    row = rows(report)["claude"]
    assert report["ok"] is False and row["status"] == "fail" and row["fix"]
    assert "exited 3" in cast(str, row["detail"]) and "broken shim" in cast(str, row["detail"])
    first = cast(dict[str, object], json.loads(executable.with_name("claude.log").read_text().splitlines()[0]))
    environment = cast(dict[str, str], first["environment"])
    assert first["argv"] == ["--version"]
    assert environment["PATH"].startswith(f"{executable.parent}:")
    assert environment["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] == "0" and environment["CLAUDE_CODE_DISABLE_BUNDLED_SKILLS"] == "1"


@pytest.fixture
def claude_with_socat(host_bin: Callable[[str], Path], monkeypatch: pytest.MonkeyPatch) -> Path:
    executable = host_bin("ok")
    executable.with_name("socat").symlink_to("bwrap")
    monkeypatch.setattr(_sandbox, "SANDBOX_HELPERS", ("socat",))
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(_transport, "nested_userns_blocked", lambda: False)
    return executable


@pytest.mark.ac("skillz-pragmatic-autoimprove:AC-4")
def test_a_long_bridge_path_stops_before_either_call_and_a_short_path_keeps_both(
        claude_with_socat: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    budget = Budget(2, 120, 0)
    transport = ClaudeCode("m", budget, lambda: None, claude_with_socat)
    try:
        with tempfile.TemporaryDirectory(prefix="", dir="/var/tmp") as short:
            long = Path(short) / ("x" * 20)
            long.mkdir(mode=0o700)
            monkeypatch.setattr(tempfile, "tempdir", str(long))
            with pytest.raises(CodedError, match="HTTP.*112 bytes.*108") as caught:
                _ = transport.preflight()
            assert caught.value.code == "sandbox-unavailable"
            assert budget.calls == 0 and not claude_with_socat.with_name("claude.log").exists()

            monkeypatch.setattr(tempfile, "tempdir", short)
            result = transport.preflight()
            assert result["isolation"] == "passed" and result["live_calls"] == budget.calls == 2
    finally:
        transport.close()


@pytest.mark.ac("skillz-pragmatic-autoimprove:AC-4")
@pytest.mark.parametrize(("platform", "prefix", "failure"), [
    ("linux", "x" * 21, "HTTP bridge socket path is 112 bytes"),
    ("linux", "x" * 16, None),  # SOCKS fits at exactly 108 bytes.
    ("linux", "x" * 15 + "é", "SOCKS bridge socket path is 109 bytes"),
    ("darwin", "x" * 21, None),  # The macOS sandbox does not need socat.
])
def test_doctor_checks_bridge_paths_in_bytes(
        claude_with_socat: Path, monkeypatch: pytest.MonkeyPatch, platform: str, prefix: str, failure: str | None) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    with tempfile.TemporaryDirectory(prefix=prefix, dir="/var/tmp") as root:
        monkeypatch.setattr(tempfile, "tempdir", root)
        report = _doctor.doctor("claude")
    checks = rows(report)
    assert report["live_calls"] == 0 and checks["skill-inventory"]["status"] == "pass"
    assert checks["live-isolation"]["status"] == "needs-live"
    probe = checks["sandbox-probe"]
    if failure is None:
        assert report["ok"] is True and probe["status"] == "pass"
    else:
        assert report["ok"] is False and probe["status"] == "fail"
        assert failure in str(probe["detail"]) and "108" in str(probe["detail"])
        assert "TMPDIR" in str(probe["fix"]) and "shorter private" in str(probe["fix"])
    logged = claude_with_socat.with_name("claude.log").read_text()
    assert cast(dict[str, object], json.loads(logged))["argv"] == ["--version"]
