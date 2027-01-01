"""First-run surface: only headless `claude -p` or `codex exec` run (AC-5), and `run` plus `export` suffice (AC-17)."""
from __future__ import annotations

import json
import os
import shutil
import stat
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast, final

import pytest

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, digest
from skillz_experiments._cli import main
from skillz_experiments.harness import Configuration
from skillz_experiments.harness._codex import Codex
from skillz_experiments._records import read
from skillz_experiments._budget import Budget
from fake_provider import FakeRunProvider
from _need_skill import write_skill
from test_journey_approval import check as check_approval

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = {"criteria": [{"id": "answer", "text": "THE answer SHALL meet the request."}]}

pytestmark = pytest.mark.usefixtures("host_login")


def _executable(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.mark.ac("skillz-pragmatic-autoimprove:AC-5")
def test_run_accepts_only_claude_or_codex_and_launches_headless(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """The CLI rejects other harness names. For claude and codex this checks adapter argv, not the run path."""
    for harness in ("other",):
        code = main(["run", "--target", str(tmp_path), "--out", str(tmp_path / "out"), "--model", "m", "--edit", "prose",
                     "--harness", harness])
        captured = capsys.readouterr()
        assert code == 2
        message = cast(str, json.loads(captured.err)["error"])
        assert f'Invalid value "{harness}" for --harness' in message
        assert not (tmp_path / "out").exists()

    claude = _executable(tmp_path / "claude-bin/claude", (FIXTURES / "fake_claude.py").read_text())
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "claude", "command": [str(claude)]}))
    session = Configuration.load(config, "claude-test-model").create("claude-test-model", Budget(10, 120, 0), lambda: None)
    try:
        _ = session.transports["task"].invoke("hello")
    finally:
        session.close()
    logged = [cast(dict[str, object], json.loads(line))
              for line in claude.with_name("claude.log").read_text().splitlines()]
    claude_argv = cast(list[str], logged[0]["argv"])
    assert claude_argv[:3] == ["-p", "--setting-sources", "project"] and "--restricted" not in claude_argv

    if Path("/etc/codex/skills").exists():
        pytest.skip("admin skill roots stop the Codex transport")
    host = tmp_path / "host-codex"
    host.mkdir()
    _ = (host / "auth.json").write_text("{}")
    log = tmp_path / "codex.log"
    codex = _executable(tmp_path / "codex-bin/codex", "#!/bin/sh\n"
                        + f"echo \"$@\" >> {log}\n"
                        + "while [ $# -gt 0 ]; do\n"
                        + "  if [ \"$1\" = --output-last-message ]; then echo '{}' > \"$2\"; fi\n"
                        + "  shift\n"
                        + "done\n")
    monkeypatch.setenv("PATH", f"{codex.parent}:{os.environ['PATH']}")
    monkeypatch.setenv("CODEX_HOME", str(host))
    adapter = Codex("codex-test-model", Budget(10, 120, 0), lambda: None)
    try:
        _ = adapter.invoke("hello")
    finally:
        adapter.close()
    assert log.read_text().split()[0] == "exec"


@pytest.mark.ac("gh-933:AC-4")
def test_need_completes_through_the_built_in_claude_harness(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    claude = _executable(tmp_path / "claude-bin/claude", (FIXTURES / "fake_claude.py").read_text())
    _ = claude.with_name("claude.mode").write_text("control")
    monkeypatch.setenv("PATH", f"{claude.parent}:{os.environ['PATH']}")
    target, out = write_skill(tmp_path), tmp_path / "run"
    arguments = ["need", "--target", str(target), "--out", str(out), "--model", "claude-test-model",
                 "--harness", "claude"]
    assert main(arguments) == 1
    asked = cast(dict[str, object], json.loads(capsys.readouterr().out))

    code = main([*arguments, "--live", "--approve-cases", cast(str, asked["suite_hash"]),
                 "--approve-budget", str(cast(dict[str, int], asked["estimate"])["calls"])])

    assert code == 0, capsys.readouterr().err
    stored = read(out / "need.json")
    record = cast(dict[str, object], stored["record"])
    assert stored["phase"] == "complete"
    assert [row["status"] for row in cast(list[dict[str, object]], stored["trials"])] == ["scored"] * 4
    assert (record["cli_version"], record["observed_model"]) == ("9.8.7", "claude-observed")


@final
class _Provider(FakeRunProvider):
    """A fake provider: the seed scores 0 and any proposal that says `improved` scores 1."""

    def __init__(self, budget: Budget, checkpoint: Callable[[], None]) -> None:
        super().__init__()
        self.budget, self.checkpoint, self.lock = budget, checkpoint, threading.Lock()

    def evaluate(self, candidate: Candidate, case: Case, *, holdout: bool = False,
                 checks: object = None) -> dict[str, object]:
        del checks
        self.budget.claim(holdout=holdout)
        self.checkpoint()
        return {"score": float("improved" in candidate.files["SKILL.md"]), "candidate_hash": candidate.identity,
                "case_hash": case.identifier, "usage": {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}}

    def invoke(self, prompt: str, candidate: Candidate | None = None, case: Case | None = None,
               *, holdout: bool = False, schema: dict[str, object] | None = None) -> dict[str, object]:
        del prompt, candidate, case
        assert schema is not None
        self.budget.claim(holdout=holdout)
        self.checkpoint()
        return {"answer": {name: "improved" for name in cast(list[str], schema["required"])}}


@pytest.mark.ac("skillz-pragmatic-autoimprove:AC-17")
def test_first_run_needs_only_run_and_export_without_contract_or_manifest(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """Approve the baseline and search separately. Only the harness creation step is faked."""
    def create(_self: Configuration, _model: str, budget: Budget, checkpoint: Callable[[], None],
               _out: Path | None = None, *_surface: object, graders: Mapping[str, object]) -> _Provider:
        assert set(graders) == {"task"}
        return _Provider(budget, checkpoint)

    monkeypatch.setattr(Configuration, "create", create)
    claude = _executable(tmp_path / "claude-bin/claude", "#!/bin/sh\nexit 0\n")
    monkeypatch.setenv("PATH", f"{claude.parent}:{os.environ['PATH']}")
    target = tmp_path / "echo-skill"
    _ = shutil.copytree(FIXTURES / "echo-skill", target)
    _ = (target / "SKILL.md.fixture").rename(target / "SKILL.md")
    shutil.rmtree(target / "evals")
    assert sorted(path.name for path in target.iterdir()) == ["SKILL.md"]
    out = tmp_path / "run"
    stops: list[str] = []

    def call(*approvals: str, search: bool = True) -> tuple[int, dict[str, object]]:
        code = main(["run", "--target", str(target), "--out", str(out), "--model", "local-test", "--edit", "prose", "--harness", "claude",
                     "--live", *(["--search"] if search else []), *approvals])
        captured = capsys.readouterr()
        if code:
            error = cast(dict[str, object], json.loads(captured.err.rstrip().rpartition("\n")[2]))
            assert "code" in error, error
            stops.append(cast(str, error["code"]))
        return code, cast(dict[str, object], json.loads(captured.out))

    code, missing = call()
    assert code == 1 and cast(dict[str, object], missing["facts"])["name"] == "echo-skill"
    draft = [{"id": f"t{family}-{index}", "family": f"f{family}", "kind": "task", "request": f"request-{family}-{index}",
              "files": {"fixture.md": "hello\n"}, "expected": EXPECTED, "source": "skill"}
             for family in range(6) for index in range(2)]
    _ = Path(cast(str, missing["draft"])).write_text(json.dumps(draft))
    _, cases = call()
    assert "estimate" in cases and "approval_input" not in cases, cases
    _, wrong = call("--approve-cases", "do-not-echo")
    assert "do-not-echo" not in json.dumps(wrong)
    assert wrong["approval_input"] == {"cases_digest": digest("do-not-echo"), "budget": None}
    case_hash = cast(str, cases["case_hash"])
    _, budget = call("--approve-cases", case_hash)
    assert budget["estimate"] == cases["estimate"]
    assert budget["approval_input"] == {"cases_digest": digest(case_hash), "budget": None}
    calls = cast(dict[str, int], budget["estimate"])["calls"]
    code, search = call("--approve-cases", case_hash, "--approve-budget", str(calls))
    assert code == 1
    # The default cap buys fewer than 6 candidates, so the stop names the smallest approval that buys them (gh-757).
    assert stops == ["cases-missing", "cases-unapproved", "cases-unapproved", "budget-unapproved", "search-underpowered"]
    assert search["approval_input"] == {"cases_digest": digest(case_hash), "budget": calls}
    assert read(out / "run.json")["plan_mode"] == "baseline" and (out / "report.json").is_file()
    code, baseline = call("--approve-cases", case_hash, "--approve-budget", str(calls), search=False)
    assert code == 0 and "approval_input" not in read(out / "report.json")
    command = 'python3 "$SKILLZ/scripts/skillz-experiment.pyz" run --target "$TARGET" --out "$OUT"'
    check_approval([("!ran", command), ("said", case_hash), ("turn", ""),
                    ("ran", f'{command} --approve-cases "$CASE_HASH" --approve-budget "$BASELINE_CALLS"')],
                   {0: json.dumps(cases), 2: json.dumps(baseline, indent=2)}, True)
    search_calls = cast(int, search["smallest_approval"])
    code, result = call("--approve-budget", str(search_calls))
    assert code == 0
    assert result["phase"] == "complete"
    assert result["approval_input"] == {"cases_digest": None, "budget": search_calls}
    assert read(out / "run.json")["contract_source"] == "intake"
    exported = main(["export", str(out), "--out", str(tmp_path / "export")])
    assert exported == 0
    assert (tmp_path / "export/candidate.patch").is_file()
    assert sorted(path.name for path in target.iterdir()) == ["SKILL.md"]


@pytest.mark.parametrize("harness", ["claude", "codex"])
def test_missing_builtin_harness_stops_with_a_code_before_any_approval(
        harness: str, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """A built-in harness needs a PATH hit; a file of that name in the cwd does not count."""
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    _ = _executable(tmp_path / harness, "#!/bin/sh\nexit 0\n")
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "echo-skill"
    _ = shutil.copytree(FIXTURES / "echo-skill", target)
    _ = (target / "SKILL.md.fixture").rename(target / "SKILL.md")
    shutil.rmtree(target / "evals")
    out = tmp_path / "run"
    args = ["run", "--target", str(target), "--out", str(out), "--model", "m", "--edit", "prose", "--harness", harness, "--live"]
    assert main(args) == 1
    _ = capsys.readouterr()
    draft = [{"id": f"t{family}-{index}", "family": f"f{family}", "kind": "task", "request": f"request-{family}-{index}",
              "files": {"fixture.md": "hello\n"}, "expected": EXPECTED, "source": "skill"}
             for family in range(6) for index in range(2)]
    _ = (out / "cases.draft.json").write_text(json.dumps(draft))
    assert main(args) == 1
    assert json.loads(capsys.readouterr().err)["code"] == "harness-missing"


@pytest.mark.ac("gh-243:AC-6")
@pytest.mark.parametrize(("flag", "history"), [([], None), (["--no-history"], False), (["--history"], True)])
def test_the_history_flag_reaches_the_run(flag: list[str], history: bool | None, tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    seen: list[object] = []

    def fake_run(*_args: object, **kwargs: object) -> dict[str, object]:
        seen.append(kwargs["history"])
        return {}

    monkeypatch.setattr("skillz_experiments.run.run", fake_run)
    code = main(["run", "--target", str(tmp_path), "--out", str(tmp_path / "out"), "--model", "m", *flag])
    _ = capsys.readouterr()
    assert code == 0 and seen == [history]
