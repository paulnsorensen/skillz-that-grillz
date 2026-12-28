"""Exercise reviewed grader checks during approval and search."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import CodedError, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
from claude_run import run
from skillz_experiments.run import Stop
from test_command_cases import SCRIPT, command_target
from test_reviewed_graders import Capture, plan_review as _plan
from test_run_search import MODEL, Search

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")


@pytest.mark.parametrize("mode", ["executable", "path", "script", "warnings", "xoption"])
def test_review_rejects_replaced_command_before_approval_and_search(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    target, draft = command_target(tmp_path)
    cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    write(out / DRAFT_NAME, cases)
    script = tmp_path / "grader"
    log = tmp_path / "grader-runs"
    source = f"#!{sys.executable}\nfrom pathlib import Path\nPath({str(log)!r}).touch()\n" + SCRIPT
    _ = script.write_text(source)
    script.chmod(0o700)
    if mode in {"script", "warnings", "xoption"}:
        interpreter = tmp_path / "interpreter"
        interpreter.symlink_to(sys.executable)
        flags = {"script": ["-I", "-W", "ignore", "-X", "utf8", "--"],
                 "warnings": ["-ItWignore"], "xoption": ["-IX", "utf8"]}[mode]
        argv = [str(interpreter), *flags, str(script)]
    elif mode == "path":
        monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
        argv = [script.name]
    else:
        argv = [str(script)]
    path = target / "evals/autoimprove.json"
    contract = read(path)
    kinds = mapping(contract["kinds"])
    kinds["task"] = {"grader": "command", "argv": argv}
    kinds["rewrite"] = {"grader": "command", "argv": [str(tmp_path / "unselected")]}
    write(path, contract)
    preview = mapping(_plan(target, out / DRAFT_NAME, capsys)["preview"])
    assert not log.exists()
    review = str(preview["review_hash"])
    state = Search(target)
    state.score_of = lambda _text, _split: 0.0
    state.extra = {"scores": {"command": 0.0}}
    replaced = source.replace("answer == 'pass'", "answer == 'different'")
    _ = script.write_text(replaced)
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, review=review, factory=state.factory)
    assert refused.value.code == "review-changed"
    assert not (out / "run.json").exists()
    assert not log.exists()

    _ = script.write_text(source)
    with pytest.raises(Stop) as pending:
        _ = run(target, out, MODEL, review=review, factory=state.factory)
    assert pending.value.code == "cases-unapproved"
    calls = int(str(mapping(pending.value.data["estimate"])["calls"]))
    _ = run(target, out, MODEL, live=True, review=review, factory=state.factory,
            approve_cases=str(pending.value.data["case_hash"]), approve_budget=calls)
    assert not log.exists()
    calls = state.search_calls
    _ = script.write_text(replaced)
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, search=True, factory=state.factory)
    assert refused.value.code == "review-changed"
    assert state.search_calls == calls
    assert not log.exists()

    _ = script.write_text(source)
    search_calls = int(str(mapping(preview["estimate"])["calls"]))
    with pytest.raises(Stop) as approved:
        _ = run(target, out, MODEL, search=True, approve_budget=search_calls, factory=state.factory)
    assert approved.value.code == "live-required"
    assert read(out / "run.json")["plan_mode"] == "search"
    _ = script.write_text(replaced)
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, search=True, live=True, factory=state.factory)
    assert refused.value.code == "review-changed"
    assert state.search_calls == calls
    assert not log.exists()
