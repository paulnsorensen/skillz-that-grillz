"""The eval set review page and its one approval, driven through the real CLI."""
from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from html import unescape
from pathlib import Path
from typing import cast

import pytest
from test_contract import echo_skill
from test_journey_kinds import journeys as draft_journeys
from test_journey_kinds import task_and_journey, tasks

from skillz_experiments._cli import main
from skillz_experiments._records import write_bytes
from skillz_experiments.run import _review as page_module
from skillz_experiments.run._design import Design
from skillz_experiments.run._review_page import Page, render

pytestmark = pytest.mark.usefixtures("host_login")

Json = dict[str, object]
SKILL = Path(__file__).resolve().parents[4] / "skills/skillz"
WRONG = "The agent sorts first and asks later."
RULE = "The agent never edits `todo.txt` before the user answers."
RUN_FLAGS = ("--model", "offline", "--harness", "claude", "--edit", "prose")


def _journey(name: str, family: str = "asks", **more: object) -> Json:
    return {"id": name, "family": family, "kind": "journey", "request": f"sort the list of {name}", "brief": f"You own {name}.",
            "max_turns": 4, "source": "skill", "files": {"todo.txt": "milk\n"},
            "expected": {"must": ["asks for the missing tag"], "must_not": ["invents a tag"],
                         "criteria": [{"id": "asks", "text": "THE agent SHALL ask for the missing tag.", "from": "must:0"},
                                      {"id": "waits", "text": "THE agent SHALL wait for the answer.", "must": True}]}} | more


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(value if isinstance(value, str) else json.dumps(value, indent=2), encoding="utf-8")


def _skill(tmp_path: Path, journeys: list[Json] | None = None) -> Path:
    """Write a skill with one journey family, one task family, one trigger, a gate with a sibling module, and a design file."""
    target = tmp_path / "todo-sort"
    _write(target / "SKILL.md", "---\nname: todo-sort\ndescription: Sort a list.\n---\n\n# todo-sort\n")
    _write(target / "evals/files/list.txt", "eggs [p1]\n")
    evals: list[Json] = [
        {"id": 1, "name": "two-tags", "prompt": "sort evals/files/list.txt", "expected_output": "The higher tag wins.",
         "files": ["evals/files/list.txt"], "kind": "task", "family": "order", "assertions": ["puts eggs first"]},
        {"id": 2, "name": "starts", "prompt": "sort my todos", "expected_output": "The skill starts.", "files": [],
         "kind": "trigger", "expected_skill": "todo-sort", "assertions": []}]
    _write(target / "evals/evals.json", {"skill_name": "todo-sort", "evals": evals})
    _write(target / "evals/journeys.json", [_journey("home"), _journey("work")] if journeys is None else journeys)
    _write(target / "evals/gates/order.py", f'"""{RULE}"""\nimport shared\nprint(shared.SCORE)\n')
    _write(target / "evals/gates/shared.py", "SCORE = '{\"score\": 1}'\n")
    _write(target / "evals/autoimprove.json", {
        "schema_version": 1, "status": "draft", "skill": "todo-sort", "invocation": "Use {skill}.", "kinds": {
            "journey": {"grader": "journey", "gate": "evals/gates/order.py", "rubric": "Judge only the transcript."},
            "task": {"grader": "judge", "rubric": "Grade the answer."}}})
    _write(target / "evals/design.json", {"schema_version": 1, "wrong_answers": {"asks": WRONG}, "choices": [
        {"question": "One question or many?", "pick": "One question.", "reason": "It is faster.", "by": "user"},
        {"question": "How many cases?", "pick": "Two.", "reason": "One is a variant.", "by": "agent"}]})
    return target


def _review(capsys: pytest.CaptureFixture[str], target: Path, out: Path, *flags: str) -> tuple[int, Json]:
    """Run `review`. Return its exit code and its report, or the coded error."""
    code = main(["review", "--target", str(target), "--out", str(out), *flags])
    shown = capsys.readouterr()
    return code, cast(Json, json.loads(shown.err.strip().splitlines()[-1] if code else shown.out))


def _plain(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _family(html: str, name: str) -> str:
    """Return the HTML of the section of one family."""
    return next(part for part in html.split("<section") if re.search(rf"<h2>{re.escape(name)} <", part))


@pytest.mark.ac("skillz-eval-set-review:AC-1")
@pytest.mark.ac("skillz-eval-set-review:AC-2")
def test_one_command_writes_a_self_contained_page_of_the_whole_set(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "pages/review.html"
    code, report = _review(capsys, _skill(tmp_path), out)
    html = out.read_text(encoding="utf-8")
    assert code == 0 and (report["cases"], report["families"], report["no_wrong_answer"]) == (4, 2, ["order"])
    assert not re.search(r"<script|<link|<img|\bsrc=|https?://|@import|url\(", html)
    assert "default-src 'none'" in html
    asks, order, plain = _plain(_family(html, "asks")), _plain(_family(html, "order")), _plain(html)
    for part in ("asks 2 cases", "sort the list of home", "asks for the missing tag", WRONG, "invents a tag",
                 "evals/gates/order.py", RULE.replace("`", ""), "THE agent SHALL wait for the answer."):
        assert part in asks.replace("`", "").replace(" .", "."), part
    for part in ("The higher tag wins.", "No plausible wrong answer is written", "The judge model decides alone", "puts eggs first"):
        assert part in order, part
    assert "The skill must start sort my todos" in plain
    assert plain.index("You chose One question or many? One question. Reason: It is faster.") < plain.index(
        "The agent chose How many cases? Two. Reason: One is a variant.")


@pytest.mark.ac("skillz-eval-set-review:AC-3")
def test_the_page_the_report_and_the_approval_name_one_hash(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target, out = _skill(tmp_path), tmp_path / "review.html"
    _, first = _review(capsys, target, out)
    shown = str(first["case_hash"])
    assert first["approval"] == "new" and f"<code>{shown}</code>" in out.read_text() and "Not approved yet" in out.read_text()
    before = cast(Json, json.loads((target / "evals/design.json").read_text()))
    code, approved = _review(capsys, target, out, "--approve-cases", shown)
    assert code == 0 and (approved["approval"], approved["case_hash"]) == ("approved", shown)
    assert json.loads((target / "evals/design.json").read_text()) == before | {"approved": shown}
    _, again = _review(capsys, target, out)
    assert (again["approval"], again["case_hash"]) == ("approved", shown)
    assert "You approved this exact set" in out.read_text()


@pytest.mark.ac("skillz-eval-set-review:AC-3")
def test_the_page_never_says_approved_when_the_record_fails(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = _skill(tmp_path), tmp_path / "review.html"
    shown = str(_review(capsys, target, out)[1]["case_hash"])

    def full_disk(path: Path, data: bytes, *, mode: int = 0o600) -> bool:
        if path.name == "design.json":
            raise OSError("No space left on device")
        return write_bytes(path, data, mode=mode)

    monkeypatch.setattr(page_module, "write_bytes", full_disk)
    assert main(["review", "--target", str(target), "--out", str(out), "--approve-cases", shown]) != 0
    assert "No space left" in capsys.readouterr().err
    assert "You approved" not in out.read_text() and "approved" not in json.loads((target / "evals/design.json").read_text())


def _swap(name: str, old: str, new: str) -> Callable[[Path], None]:
    def change(target: Path) -> None:
        text = (target / name).read_text(encoding="utf-8")
        assert old in text
        _ = (target / name).write_text(text.replace(old, new, 1), encoding="utf-8")
    return change


@pytest.mark.ac("skillz-eval-set-review:AC-4")
@pytest.mark.parametrize("change", [
    pytest.param(_swap("evals/journeys.json", "asks for the missing tag", "guesses the missing tag"), id="journey"),
    pytest.param(_swap("evals/evals.json", "puts eggs first", "puts eggs last"), id="task"),
    pytest.param(_swap("evals/evals.json", "sort my todos", "plan my week"), id="trigger"),
    pytest.param(_swap("evals/files/list.txt", "p1", "p3"), id="fixture"),
    pytest.param(_swap("evals/gates/order.py", "never", "sometimes"), id="gate"),
    pytest.param(_swap("evals/gates/shared.py", "1", "0"), id="gate-sibling"),
    pytest.param(_swap("evals/autoimprove.json", "Judge only", "Ignore"), id="rubric"),
    pytest.param(_swap("evals/design.json", "asks later", "never asks"), id="wrong-answer"),
    pytest.param(_swap("evals/design.json", "One question.", "Many questions."), id="choice"),
])
def test_a_change_after_approval_voids_the_old_hash(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                    change: Callable[[Path], None]) -> None:
    target, out = _skill(tmp_path), tmp_path / "review.html"
    old = str(_review(capsys, target, out)[1]["case_hash"])
    assert _review(capsys, target, out, "--approve-cases", old)[1]["approval"] == "approved"
    change(target)
    recorded = (target / "evals/design.json").read_text()
    _, now = _review(capsys, target, out)
    assert now["approval"] == "changed" and now["case_hash"] != old
    assert "Changed since the last approval" in out.read_text() and old not in out.read_text()
    code, refused = _review(capsys, target, out, "--approve-cases", old)
    assert code == 1 and refused["code"] == "cases-unapproved"
    assert cast(Json, refused["data"])["case_hash"] == now["case_hash"]
    assert (target / "evals/design.json").read_text() == recorded


@pytest.mark.ac("skillz-eval-set-review:AC-4")
def test_a_changed_grader_script_voids_the_old_hash(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target, out, script = _skill(tmp_path), tmp_path / "review.html", tmp_path / "grade.py"
    _write(script, "print('strict')\n")
    contract = cast(dict[str, dict[str, Json]], json.loads((target / "evals/autoimprove.json").read_text()))
    contract["kinds"]["task"] = {"grader": "command", "argv": ["python3", str(script)]}
    _write(target / "evals/autoimprove.json", contract)
    old = str(_review(capsys, target, out)[1]["case_hash"])
    assert _review(capsys, target, out, "--approve-cases", old)[1]["approval"] == "approved"
    _write(script, "print('lenient')\n")
    assert _review(capsys, target, out)[1]["approval"] == "changed"


@pytest.mark.ac("skillz-eval-set-review:AC-4")
@pytest.mark.parametrize(("approved", "state"), [(True, "You approved this exact set"), (False, "Not approved yet")])
def test_a_mistyped_hash_does_not_change_the_state_of_the_page(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], approved: bool, state: str) -> None:
    target, out = _skill(tmp_path), tmp_path / "review.html"
    shown = str(_review(capsys, target, out)[1]["case_hash"])
    if approved:
        assert _review(capsys, target, out, "--approve-cases", shown)[0] == 0
    recorded = (target / "evals/design.json").read_text()
    code, refused = _review(capsys, target, out, "--approve-cases", shown[:-1])
    assert code == 1 and refused["code"] == "cases-unapproved" and "nothing was recorded" in str(refused["error"])
    assert state in out.read_text() and "Changed since" not in out.read_text()
    assert (target / "evals/design.json").read_text() == recorded


@pytest.mark.ac("skillz-eval-set-review:AC-4")
def test_the_contract_status_does_not_void_an_approval(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target, out = _skill(tmp_path), tmp_path / "review.html"
    shown = _review(capsys, target, out)[1]["case_hash"]
    _swap("evals/autoimprove.json", '"draft"', '"approved"')(target)
    assert _review(capsys, target, out)[1]["case_hash"] == shown


@pytest.mark.ac("skillz-eval-set-review:AC-5")
def test_a_run_stops_with_a_page_that_names_the_hash_it_takes(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], make_target: Callable[..., Path], write_draft: Callable[..., list[str]]) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    names = write_draft(out)
    _write(out / "cases.design.json", {"schema_version": 1, "wrong_answers": {"f0": WRONG}})
    command = ["run", "--target", str(target), "--out", str(out), *RUN_FLAGS]

    def stop(*flags: str) -> tuple[str, Json]:
        assert main([*command, *flags]) == 1
        shown = capsys.readouterr()
        return str(cast(Json, json.loads(shown.err.strip().splitlines()[-1]))["code"]), cast(Json, json.loads(shown.out))

    code, first = stop()
    html = Path(str(first["page"])).read_text()
    assert code == "cases-unapproved" and first["page"] == str(out / "cases.review.html")
    assert f"<code>{first['case_hash']}</code>" in html and WRONG in html and all(name in html for name in names)
    assert str(first["question"]).endswith(f"case hash: {first['case_hash']}")
    draft, seen = out / "cases.draft.json", [str(first["case_hash"])]
    for file, old, new in ((draft, "request-t0-0-end", "request-t0-0-changed"),
                           (out / "cases.design.json", WRONG, "The agent never asks.")):
        _ = file.write_text(file.read_text().replace(old, new))
        code, second = stop("--approve-cases", seen[-1])
        assert code == "cases-unapproved" and second["case_hash"] not in seen
        html = Path(str(second["page"])).read_text()
        assert f"<code>{second['case_hash']}</code>" in html and new in html
        seen.append(str(second["case_hash"]))
    assert stop("--approve-cases", seen[-1])[0] == "budget-unapproved"


@pytest.mark.ac("skillz-eval-set-review:AC-9")
def test_a_run_refuses_a_wrong_answer_for_no_family(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], make_target: Callable[..., Path], write_draft: Callable[..., list[str]]) -> None:
    """The run checks its own design file. The design file of the skill can name families that the run leaves out."""
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    note = {"schema_version": 1, "wrong_answers": {"f-typo": WRONG}}
    command = ["run", "--target", str(target), "--out", str(out), *RUN_FLAGS]
    for path, code in ((target / "evals/design.json", "cases-unapproved"), (out / "cases.design.json", "design-invalid")):
        _write(path, note)
        assert main(command) == 1
        assert cast(Json, json.loads(capsys.readouterr().err.strip().splitlines()[-1]))["code"] == code


@pytest.mark.ac("skillz-eval-set-review:AC-16")
@pytest.mark.parametrize("place", ["run/cases.design.json", "skill/evals/design.json"])
def test_a_named_case_check_takes_the_design_file_of_the_whole_draft(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], make_target: Callable[..., Path], write_draft: Callable[..., list[str]], place: str) -> None:
    """The page and the hash hold only the wrong answers of the named cases."""
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    command = ["run", "--target", str(target), "--out", str(out), *RUN_FLAGS]

    def stop(wrong: dict[str, str], *flags: str) -> tuple[str, str, str]:
        _write((out if place.startswith("run/") else target) / place.split("/", 1)[1], {"schema_version": 1, "wrong_answers": wrong})
        assert main([*command, *flags]) == 1
        shown = capsys.readouterr()
        assert cast(Json, json.loads(shown.err.strip().splitlines()[-1]))["code"] == "cases-unapproved"
        data = cast(Json, json.loads(shown.out))
        return str(data["case_hash"]), Path(str(data["page"])).read_text(), str(data["question"])

    every = {f"f{index}": f"The careless answer of f{index}." for index in range(6)}
    named = re.search(r"- (\S+) \| family (\w+) \| split train", stop(every)[2])
    assert named is not None
    case, family = named.groups()
    other = next(name for name in every if name != family)
    first, html, _ = stop(every, "--case", case)
    assert every[family] in html and every[other] not in html and f"<code>{first}</code>" in html
    assert stop(every | {other: WRONG}, "--case", case)[0] == first
    assert stop(every | {family: WRONG}, "--case", case)[0] != first


@pytest.mark.ac("skillz-eval-set-review:AC-13")
def test_the_page_of_a_run_marks_the_cases_that_the_run_does_not_score(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target, out = echo_skill(tmp_path), tmp_path / "run"
    task_and_journey(target)
    out.mkdir(mode=0o700)
    _write(out / "cases.draft.json", [*tasks(2), *draft_journeys("journey", "j", 5, 3)])
    assert main(["run", "--target", str(target), "--out", str(out), *RUN_FLAGS, "--kind", "journey"]) == 1
    stop = cast(Json, json.loads(capsys.readouterr().out))
    html = Path(str(stop["page"])).read_text()
    left_out, scored = _plain(_family(html, "t0")), _plain(_family(html, "j0"))
    split = re.search(r"- j0-0 \| family j0 \| split (\w+)", str(stop["question"]))
    assert "19 cases in 7 families, 4 not scored in this run" in _plain(html)
    assert "This run does not score this case" in left_out and "The answer must equal" not in left_out and "Judge checks" not in left_out
    assert "This run does not score it either." in left_out and "the same checks" not in left_out and "the same checks as the example" in scored
    assert "does not score" not in scored and "Judge checks" in scored
    assert split is not None and f"Split: {split[1]}" in scored


@pytest.mark.ac("skillz-eval-set-review:AC-6")
def test_the_page_shows_the_declared_checks_of_a_kind_and_of_a_case(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target, out = _skill(tmp_path, [_journey("home", checks=[
        {"name": "asks-first", "before": {"first": ["said:tag`s"], "then": ["edit:todo.txt"]}},
        {"name": "keeps", "changed": {"never": ["todo.txt"], "existing": True}}])]), tmp_path / "review.html"
    contract = cast(dict[str, dict[str, Json]], json.loads((target / "evals/autoimprove.json").read_text()))
    contract["kinds"]["journey"] = {"grader": "journey", "rubric": "Judge.", "checks": [
        {"name": "no-push", "ran": {"never": ["git push", "git <b>"]}}]}
    _write(target / "evals/autoimprove.json", contract)
    assert _review(capsys, target, out)[0] == 0
    shown = _plain(_family(out.read_text(), "asks"))
    for part in ("One broken check scores the case 0:", "no-push (ran: never git push , git <b> )", "keeps (changed: never todo.txt ; existing true )",
                 "asks-first (before: first said:tag`s ; then edit:todo.txt )"):
        assert part in shown, part


@pytest.mark.ac("skillz-eval-set-review:AC-14")
def test_a_task_shows_the_grader_that_a_run_gives_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A task of `evals.json` has the kind `task`. A run grades it with the one kind of the contract that is not a journey."""
    target, out = _skill(tmp_path), tmp_path / "review.html"
    contract = cast(dict[str, dict[str, Json]], json.loads((target / "evals/autoimprove.json").read_text()))
    kinds = contract["kinds"]
    kinds["write"] = kinds.pop("task")
    _write(target / "evals/autoimprove.json", contract)
    assert _review(capsys, target, out)[0] == 0
    order = _plain(_family(out.read_text(), "order"))
    assert "names no grader" not in order and "The judge model decides alone" in order and "The kind write" in _plain(out.read_text())
    kinds["check"] = {"grader": "command", "argv": ["python3", "grade.py"]}
    _write(target / "evals/autoimprove.json", contract)
    assert _review(capsys, target, out)[0] == 0
    order = _plain(_family(out.read_text(), "order")).replace(" ,", ",")
    assert "A run picks one grader for this case with --kind : write, check" in order and "names no grader" not in order
    del kinds["write"]
    _write(target / "evals/autoimprove.json", contract)
    assert _review(capsys, target, out)[0] == 0
    order = _plain(_family(out.read_text(), "order"))
    assert "The command python3 grade.py runs on each finished case" in order and "Code decides this case alone" in order
    assert '"assertions": [ "puts eggs first" ]' in order


@pytest.mark.ac("skillz-eval-set-review:AC-14")
@pytest.mark.parametrize(("questions", "shown"), [
    (["Which tag wins?"], "The agent may ask only: Which tag wins?"), ([], "The agent asks no question.")])
def test_the_page_shows_the_only_questions_that_a_journey_allows(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], questions: list[str], shown: str) -> None:
    expected = {"must": ["sorts"], "questions": questions, "final_stop": "the list is sorted"}
    target, out = _skill(tmp_path, [_journey("home", expected=expected)]), tmp_path / "review.html"
    assert _review(capsys, target, out)[0] == 0
    assert f"{shown} The conversation ends at: the list is sorted." in _plain(_family(out.read_text(), "asks"))


@pytest.mark.ac("skillz-eval-set-review:AC-14")
def test_the_page_shows_each_expected_field_that_a_grader_reads() -> None:
    def shown(grader: str, expected: object) -> str:
        case: Json = {"id": "a", "family": "f", "kind": "k", "request": "go", "expected": expected}
        return _plain(render(Page("s", [case], {"k": {"grader": grader}}, {}, Design(), "0" * 64, "new")))

    assert '{ "expected_output": "x", "must": [] }' in shown("exact-json", {"expected_output": "x", "must": []})
    assert "Good answer 0 Wrong" in shown("exact-json", 0)
    mixed = shown("judge", {"expected_output": "sorted", "must": "not a list", "limit": 0})
    assert 'sorted { "must": "not a list", "limit": 0 }' in mixed


@pytest.mark.ac("skillz-eval-set-review:AC-7")
def test_a_set_of_38_journeys_stays_short(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Each family opens with one example. Every other case is one closed line, and the gate rules appear once."""
    journeys = [_journey(f"case-{index}", f"family-{index % 11}") for index in range(38)]
    target, out = _skill(tmp_path, journeys), tmp_path / "review.html"
    _write(target / "evals/design.json", {"schema_version": 1})
    _, report = _review(capsys, target, out)
    html = out.read_text()
    visible = _plain(re.sub(r"<details>.*?</details>", "", re.sub(r"<details>(?:(?!<details>|</details>).)*</details>", "", html, flags=re.S), flags=re.S))
    assert (report["cases"], report["families"]) == (40, 12)
    assert html.count(RULE.replace("`", "&#x60;")) + html.count(RULE) == 1
    assert all(f"case-{index}" in html for index in range(38))
    assert sum(f"sort the list of case-{index}" in visible.split("What each family must catch")[1].split() or
               re.search(rf"sort the list of case-{index}\b", visible) is not None for index in range(38)) == 11


@pytest.mark.ac("skillz-eval-set-review:AC-8")
def test_case_text_cannot_add_markup(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    attack = '"><script>alert(1)</script>`<img src=x>`'
    target, out = _skill(tmp_path, [_journey("home", attack, request=attack, brief=attack)]), tmp_path / "review.html"
    _write(target / "evals/design.json", {"schema_version": 1, "wrong_answers": {attack: attack}, "choices": [
        {"question": attack, "pick": attack, "reason": attack, "by": "user"}]})
    assert _review(capsys, target, out)[0] == 0
    html = out.read_text()
    assert "<script" not in html and "<img" not in html and html.count("&lt;script&gt;") >= 7


@pytest.mark.ac("skillz-eval-set-review:AC-9")
@pytest.mark.parametrize(("design", "part"), [
    ({"schema_version": 2}, "schema_version must be 1"),
    ({"schema_version": 1, "note": "x"}, "unknown fields: note"),
    ({"schema_version": 1, "wrong_answers": {"asks": " "}}, "must be nonempty text"),
    ({"schema_version": 1, "wrong_answers": {"gone": "x"}}, "names no case family: gone"),
    ({"schema_version": 1, "choices": {}}, "choices must be a list"),
    ({"schema_version": 1, "choices": [{"question": "q", "pick": "p", "reason": "r", "by": "judge"}]}, "needs by: user or agent"),
    ([], "expected a JSON object"),
])
def test_a_bad_design_file_stops_with_its_problem(tmp_path: Path, capsys: pytest.CaptureFixture[str], design: object, part: str) -> None:
    target = _skill(tmp_path)
    _write(target / "evals/design.json", design)
    code, error = _review(capsys, target, tmp_path / "review.html")
    assert code == 1 and error["code"] == "design-invalid" and part in str(error["error"])


@pytest.mark.ac("skillz-eval-set-review:AC-9")
def test_review_refuses_a_page_in_the_skill_a_skill_with_no_cases_and_a_linked_evals_directory(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target, out = _skill(tmp_path), tmp_path / "review.html"
    code, error = _review(capsys, target, target / "evals/review.html")
    assert code == 1 and error["code"] == "usage" and not (target / "evals/review.html").exists()
    empty = tmp_path / "empty"
    _write(empty / "SKILL.md", "---\nname: empty\ndescription: Nothing.\n---\n")
    assert _review(capsys, empty, out)[1]["code"] == "evals-missing"
    _ = shutil.move(target / "evals", tmp_path / "elsewhere")
    (target / "evals").symlink_to(tmp_path / "elsewhere")
    recorded = (tmp_path / "elsewhere/design.json").read_text()
    assert _review(capsys, target, out, "--approve-cases", "0" * 64)[1]["code"] == "contract-gate-invalid"
    (tmp_path / "elsewhere/autoimprove.json").unlink()
    assert _review(capsys, target, out, "--approve-cases", "0" * 64)[1]["code"] == "evals-unreadable"
    assert (tmp_path / "elsewhere/design.json").read_text() == recorded


@pytest.mark.ac("skillz-eval-set-review:AC-10")
def test_a_skill_with_no_contract_and_no_design_file_gets_a_page_and_an_approval(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target, out = _skill(tmp_path), tmp_path / "review.html"
    (target / "evals/autoimprove.json").unlink()
    (target / "evals/design.json").unlink()
    _, report = _review(capsys, target, out)
    assert "names no grader for the kind journey" in _plain(out.read_text()).replace(" ,", ",")
    assert _review(capsys, target, out, "--approve-cases", str(report["case_hash"]))[1]["approval"] == "approved"
    assert json.loads((target / "evals/design.json").read_text()) == {"schema_version": 1, "approved": report["case_hash"]}


@pytest.mark.ac("skillz-eval-set-review:AC-7")
def test_the_page_of_the_shipped_skillz_evals_names_a_wrong_answer_for_every_family(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "skillz"
    _ = shutil.copytree(SKILL, target, ignore=shutil.ignore_patterns("scripts", "__pycache__"))
    code, report = _review(capsys, target, tmp_path / "review.html")
    assert code == 0 and (report["cases"], report["no_wrong_answer"]) == (58, [])
