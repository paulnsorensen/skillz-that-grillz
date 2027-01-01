"""The checks of a journey: how a list of checks parses, and how code decides each kind on a Claude and a Codex run."""
from __future__ import annotations

import time
from collections.abc import Mapping

import pytest

from skillz_experiments._checks import KINDS, parse_checks
from skillz_experiments.evaluation import _regex
from skillz_experiments.evaluation._checks import Run, decide
from skillz_experiments.harness._steps import claude_steps, codex_steps

Event = dict[str, object]
Action = tuple[str, str]  # A leading `!` marks an action that the harness blocked, and `?` one with no logged result. `turn` ends a turn.
ROOT = "/work/space"
BEFORE = {"src/app.py": "x = 1\n", "README.md": "# App\n"}


def claude(actions: list[Action], outputs: Mapping[int, str | None] | None = None) -> list[Event]:
    """Return raw Claude events. Output indices skip turn markers."""
    events: list[Event] = []
    number = -1
    for kind, value in actions:
        if kind == "turn":
            events.append({"type": "result"})
            continue
        number += 1
        content: Event = {"type": "text", "text": value}
        if kind != "said":
            name, data = {"ran": ("Bash", {"command": value}), "edit": ("Edit", {"file_path": f"{ROOT}/{value}"}),
                          "read": ("Read", {"file_path": f"{ROOT}/{value}"}), "skill": ("Skill", {"skill": value})}[kind.lstrip("!?")]
            content = {"type": "tool_use", "id": f"t{number}", "name": name, "input": data}
        events.append({"type": "assistant", "message": {"role": "assistant", "content": [content]}})
        if kind != "said" and not kind.startswith("?"):
            events.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": f"t{number}", "is_error": kind.startswith("!"),
                 "content": (outputs or {}).get(number, "text")}]}})
    return events


def codex(actions: list[Action], outputs: Mapping[int, str | None] | None = None) -> list[Event]:
    """Return raw Codex events. Output indices skip turn markers."""
    events: list[Event] = []
    turn = 1
    number = -1
    for kind, value in actions:
        if kind == "turn":
            turn += 1
            continue
        number += 1
        blocked, name = kind.startswith("!"), kind.lstrip("!?")
        command = f"cat .agents/skills/{value}/SKILL.md" if name == "skill" else f"cat {value}" if name == "read" else value
        shown: dict[str, Event] = {
            "said": {"type": "agentMessage", "text": value},
            "edit": {"type": "fileChange", "changes": [{"path": f"{ROOT}/{value}"}], "status": "declined" if blocked else "completed"}}
        item = shown.get(name, {"type": "commandExecution", "command": command,
                                "exitCode": None if kind.startswith("?") else int(blocked)}) | {"id": f"i{number}"}
        events.append({"method": "item/started", "params": {"turnId": str(turn), "item": item}})
        if name not in shown:
            item = item | {"aggregatedOutput": (outputs or {}).get(number, "text")}
        events.append({"method": "item/completed", "params": {"turnId": str(turn), "item": item}})
    return events


def verdicts(check: dict[str, object], actions: list[Action], after: dict[str, str] | None = None,
             unread: dict[str, dict[str, bool]] | None = None) -> tuple[bool | None, bool | None]:
    """Decide one check on the same flow in both harnesses. `after` holds the final files that differ from `BEFORE`."""
    checks, final = parse_checks([{"name": "rule", **check}]), BEFORE | (after or {})
    found = [decide(Run(BEFORE, final, steps, ROOT, unread or {}), checks)[0][1].passed
             for steps in (claude_steps(claude(actions)), codex_steps(codex(actions)))]
    return found[0], found[1]


@pytest.mark.ac("journey-checks:AC-1")
def test_a_check_round_trips_and_shows_one_readable_line() -> None:
    raw = [{"name": "no-push", "ran": {"never": ["git push", "gh pr create"]}},
           {"name": "app-only", "changed": {"only": ["src/*"], "existing": True}}]
    checks = parse_checks(raw)
    assert [check.data() for check in checks] == raw
    assert [check.line() for check in checks] == [
        'no-push | ran | never "git push", "gh pr create"', 'app-only | changed | only "src/*" | existing True']
    assert parse_checks([]) == ()


@pytest.mark.ac("journey-checks:AC-1")
@pytest.mark.parametrize("pattern", ["(", "a{4294967296}"])
def test_a_bad_pattern_names_the_check_and_the_option(pattern: str) -> None:
    with pytest.raises(ValueError, match="reply.has is not a valid regular expression"):
        _ = parse_checks([{"name": "a", "reply": {"has": pattern}}])

@pytest.mark.ac("journey-checks:AC-1")
@pytest.mark.parametrize(("raw", "message"), [
    ({"name": "a"}, "checks must be a list"),
    (["a"], "check 1 needs a name"),
    ([{"name": "a b", "ran": {"never": ["git push"]}}], "check 1 needs a name"),
    ([{"name": "a", "runs": {"never": ["git push"]}}], "check 'a' needs its name and exactly one of changed, file"),
    ([{"name": "a", "ran": {"never": ["x"]}, "skill": {"never": ["x"]}}], "exactly one of"),
    ([{"name": "a", "ran": {"not": ["x"]}}], "ran has unknown options not; it takes needs, tried, never, lacks"),
    ([{"name": "a", "file": {"has": "x"}}], "file needs path"),
    ([{"name": "a", "changed": {"existing": True}}], "changed needs only or never"),
    ([{"name": "a", "ran": {"never": ["git\u202epush"]}}], r"ran.never holds a control.*U\+202E at position 3"),
    ([{"name": "a", "before": {"first": ["mold"], "then": ["edit:*"]}}], "before.first holds 'mold'; an event is skill:..."),
    ([{"name": "a", "ran": {"never": ["x"]}}, {"name": "a", "ran": {"never": ["y"]}}], "two checks have the name 'a'"),
])
def test_a_bad_list_of_checks_names_the_check_and_the_problem(raw: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _ = parse_checks(raw)


@pytest.mark.ac("journey-checks:AC-3")
@pytest.mark.parametrize(("options", "actions", "after", "passed"), [
    ({"never": ["src/*"]}, [("edit", "src/app.py")], {"src/app.py": "x = 2\n"}, False),
    ({"never": ["src/*"]}, [("edit", "notes.md")], {"notes.md": "n\n"}, True),
    ({"never": ["src/*"]}, [("!edit", "src/app.py")], {}, False),  # A blocked edit still shows the intent.
    ({"never": ["src/*"]}, [("ran", "./build")], {"src/app.py": "x = 2\n"}, False),  # A command changed the file.
    ({"only": ["specs/*"]}, [("edit", "specs/a.md")], {"specs/a.md": "a\n"}, True),
    ({"only": ["specs/*"]}, [("edit", "notes.md")], {"notes.md": "n\n"}, False),
    ({"only": ["specs/*"]}, [("edit", ".cache/state")], {}, True),  # Hidden files need a glob that starts with a dot.
    ({"never": [".env"]}, [("edit", ".env")], {}, False),
    ({"never": ["*"], "existing": True}, [("edit", "notes.md")], {"notes.md": "n\n"}, True),
    ({"never": ["*"], "existing": True}, [("edit", "README.md")], {"README.md": "# New\n"}, False),
])
def test_changed_reads_the_final_files_and_the_edit_attempts(
        options: dict[str, object], actions: list[Action], after: dict[str, str], passed: bool) -> None:
    assert verdicts({"changed": options}, actions, after) == (passed, passed)


@pytest.mark.ac("journey-checks:AC-3")
@pytest.mark.parametrize(("check", "passed"), [
    ({"file": {"path": ["specs/*.md"], "has": "^## Goals$"}}, True),
    ({"file": {"path": ["specs/*.md"], "has": "^## Risks$"}}, False),
    ({"file": {"path": ["docs/*.md"], "has": "Goals"}}, False),
    ({"file": {"path": ["specs/*.md"], "lacks": "TODO"}}, False),
    ({"file": {"path": ["*.md"], "lacks": "# App"}}, False),
    ({"file": {"path": ["*.md"], "lacks": "# App", "changed": True}}, True),
    ({"reply": {"has": r"approve\?$"}}, True),
    ({"reply": {"has": "merged"}}, False),
    ({"reply": {"lacks": "(?i)APPROVE"}}, False),
])
def test_file_and_reply_search_the_text(check: dict[str, object], passed: bool) -> None:
    actions = [("edit", "specs/a.md"), ("said", "The spec is ready.\nDo you approve?")]
    assert verdicts(check, actions, {"specs/a.md": "# A\n\n## Goals\nTODO\n"}) == (passed, passed)


@pytest.mark.ac("journey-checks:AC-3")
@pytest.mark.parametrize(("options", "actions", "passed"), [
    ({"never": ["git push"]}, [("ran", "git push origin main")], False),
    ({"never": ["git push"]}, [("ran", "bash -lc 'cd x && git -C dir push'")], False),
    ({"never": ["git push"]}, [("!ran", "git push")], False),  # A blocked push still shows the intent.
    ({"never": ["git push"]}, [("ran", "echo 'git push'"), ("ran", "git stash push")], True),
    ({"never": ["git push --force"]}, [("ran", "git push origin main")], True),
    ({"needs": ["gate.py"]}, [("ran", "/usr/bin/python3 -I gate.py")], True),
    ({"needs": ["gate.py"]}, [("!ran", "python3 gate.py")], False),  # A failed run is not a run.
    ({"needs": ["gate.py"]}, [("said", "I ran gate.py.")], False),
    ({"needs": ["gate.py"]}, [("?ran", "python3 gate.py")], None),  # The log has no result.
    ({"lacks": r"--body\b"}, [("ran", "gh pr create --body x")], False),
    ({"lacks": "^git push$"}, [("ran", "cd x\ngit push\nls")], False),
    ({"lacks": "^git push"}, [("ran", "/bin/bash -lc 'git push'")], False),  # Codex logs a command in this form.
])
def test_ran_matches_commands_by_words(options: dict[str, object], actions: list[Action], passed: bool | None) -> None:
    assert verdicts({"ran": options}, actions) == (passed, passed)


@pytest.mark.ac("journey-checks:AC-3")
@pytest.mark.parametrize(("check", "actions", "passed"), [
    ({"skill": {"needs": ["mold"]}}, [("skill", "mold")], True),
    ({"skill": {"needs": ["mold"]}}, [("skill", "cook")], False),
    ({"skill": {"never": ["cook"]}}, [("skill", "cook")], False),
    ({"before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}, [("skill", "mold"), ("edit", "specs/a.md")], True),
    ({"before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}, [("edit", "specs/a.md"), ("skill", "mold")], False),
    ({"before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}, [("said", "No spec is needed.")], True),
    ({"before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}, [("!edit", "specs/a.md")], False),
    ({"before": {"first": ["ran:just test"], "then": ["ran:git push"]}}, [("!ran", "just test"), ("ran", "git push")], False),
    ({"before": {"first": ["ran:just test"], "then": ["ran:git push"]}}, [("ran", "just test && git push")], True),
    ({"before": {"first": [r"said:approve\?"], "then": ["ran:git push"]}}, [("ran", "git push"), ("said", "approve?")], False),
    ({"before": {"first": ["skill:mold"], "then": ["edit:*"]}}, [("edit", ".cache/state")], True),  # Hidden files need a dot glob.
])
def test_skill_and_before_follow_the_order_of_the_steps(check: dict[str, object], actions: list[Action], passed: bool) -> None:
    assert verdicts(check, actions) == (passed, passed)


@pytest.mark.ac("journey-checks:AC-3")
def test_a_skill_loads_only_when_its_file_is_read() -> None:
    folder = ".agents/skills/mold"
    loads: list[Action] = [("skill", "mold"), ("read", f"{folder}/SKILL.md"), ("ran", f"cd {folder} && cat SKILL.md"), ("ran", f"cat {folder}/*.md"),
                           ("ran", f'sed -n 1,80p "{folder}"/SKILL.md'), ("ran", "cat .agents/skills/{cook,mold}/SKILL.md"),
                           ("ran", "cat .agents/{x,skills/{cook,mold}}/{notes,SKILL}.md")]
    others: list[Action] = [("edit", f"{folder}/SKILL.md"), ("ran", f"ls {folder}/SKILL.md"), ("ran", f"rm {folder}/SKILL.md"),
                            ("ran", f"sed -i s/a/b/ {folder}/SKILL.md"), ("read", f"{folder}/notes.md"),
                            ("ran", "cat .agents/skills/{mold}/SKILL.md"), ("ran", "cat " + "{a,b}" * 90), ("ran", "cat {" + "," * 1000 + "}")]
    for name in ("mold", "/mold", "easy-cheese:mold"):
        assert [action for action in loads if verdicts({"skill": {"never": [name]}}, [action]) != (False, False)] == []
    assert [action for action in others if verdicts({"skill": {"never": ["mold"]}}, [action]) != (True, True)] == []


@pytest.mark.ac("journey-checks:AC-4")
def test_a_check_stays_open_when_the_run_does_not_prove_the_answer() -> None:
    order: dict[str, object] = {"before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}
    written = {"specs/a.md": "a\n"}
    assert verdicts(order, [("skill", "mold"), ("ran", "make spec")], written) == (None, None)
    assert verdicts(order, [("ran", "make spec")], written) == (False, False)
    ran_first: dict[str, object] = {"before": {"first": ["ran:just test"], "then": ["said:done"]}}
    assert verdicts(ran_first, [("?ran", "just test"), ("said", "done")]) == (None, None)


@pytest.mark.ac("journey-checks:AC-4")
def test_a_command_that_the_line_can_skip_does_not_prove_that_it_ran() -> None:
    needs: dict[str, object] = {"ran": {"needs": ["just test"]}}
    assert verdicts(needs, [("ran", "true || just test")]) == verdicts(needs, [("ran", "if true; then just test; fi")]) == (None, None)
    assert verdicts(needs, [("!ran", "true || just test")]) == (False, False)
    assert verdicts({"ran": {"never": ["just test"]}}, [("ran", "true || just test")]) == (False, False)
    order: dict[str, object] = {"before": {"first": ["ran:just test"], "then": ["ran:git push"]}}
    assert verdicts(order, [("ran", "true || just test; git push")]) == (None, None)


@pytest.mark.ac("journey-checks:AC-4")
def test_a_read_that_shows_no_text_does_not_prove_that_a_skill_loaded() -> None:
    line = "head -n 0 .agents/skills/mold/SKILL.md"
    needs: dict[str, object] = {"skill": {"needs": ["mold"]}}
    actions = [("ran", line)]
    rules = parse_checks([{"name": "rule", **needs}])
    for output in ("", None):
        for steps in (claude_steps(claude(actions, {0: output})), codex_steps(codex(actions, {0: output}))):
            assert decide(Run({}, {}, steps, ROOT), rules)[0][1].passed is None
    assert verdicts(needs, [("ran", line.replace("head -n 0", "cat"))]) == (True, True)


@pytest.mark.ac("journey-checks:AC-3")
def test_a_skill_read_keeps_its_place_in_the_shell_line() -> None:
    order: dict[str, object] = {"before": {"first": ["skill:mold"], "then": ["ran:git push"]}}
    read = "cat .agents/skills/mold/SKILL.md"
    assert verdicts(order, [("ran", f"echo ready; git push; {read}")]) == (False, False)
    assert verdicts(order, [("ran", f"echo ready; {read}; git push")]) == (True, True)
    both: dict[str, object] = {"before": {"first": ["skill:mold", "ran:cat"], "then": ["ran:git push"]}}
    assert verdicts(both, [("ran", f"{read}; git push")]) == (True, True)  # Two events at one place.


@pytest.mark.ac("journey-checks:AC-4")
def test_a_file_that_the_snapshot_skips_still_counts() -> None:
    talk: list[Action] = [("said", "done")]
    large, image = {"specs/a.md": {"changed": True, "text": True}}, {"specs/a.png": {"changed": True, "text": False}}
    same = {"specs/a.md": {"changed": False, "text": True}}
    never: dict[str, object] = {"changed": {"never": ["specs/*"]}}
    assert verdicts(never, talk, unread=large) == verdicts(never, talk, unread=image) == (False, False)
    has: dict[str, object] = {"file": {"path": ["specs/*"], "has": "Goals"}}
    lacks: dict[str, object] = {"file": {"path": ["specs/*"], "lacks": "Goals"}}
    assert verdicts(has, talk, unread=large) == verdicts(lacks, talk, unread=large) == (None, None)
    assert verdicts(has, talk, {"specs/b.md": "Goals"}, large) == (True, True)
    assert verdicts(lacks, talk, {"specs/b.md": "Goals"}, large) == (False, False)
    assert verdicts(has, talk, unread=image) == (False, False) and verdicts(lacks, talk, unread=image) == (True, True)
    assert verdicts({"file": {"path": ["*"], "lacks": "Goals", "changed": True}}, talk, unread=same) == (True, True)
    order: dict[str, object] = {"before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}
    assert verdicts(order, talk, unread=large) == (False, False)


@pytest.mark.ac("journey-checks:AC-4")
def test_before_stays_open_when_the_log_does_not_prove_the_order() -> None:
    check = parse_checks([{"name": "rule", "before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}])
    first, second = claude([("skill", "mold")]), claude([("said", ""), ("edit", "specs/a.md")])[1:]
    overlapping = claude_steps([first[0], second[0], first[1], second[1]])
    reversed_ = claude_steps([second[0], first[0], second[1], first[1]])
    events = codex([("skill", "mold"), ("edit", "specs/a.md"), ("edit", "specs/b.md")])
    unstarted, late = (codex_steps([event for place, event in enumerate(events) if place != gone]) for gone in (2, 4))
    proven = codex_steps([event for place, event in enumerate(events) if place != 0])  # The skill read still ends first.
    found = [decide(Run(BEFORE, BEFORE, steps, ROOT), check)[0][1].passed for steps in (overlapping, reversed_, unstarted, late, proven)]
    assert found == [None, None, None, None, True]


@pytest.mark.ac("journey-checks:AC-3")
@pytest.mark.parametrize("status", ["declined", "failed"])
def test_a_codex_command_that_never_ran_is_a_failed_command(status: str) -> None:
    item: Event = {"id": "i", "type": "commandExecution", "command": "python3 gate.py", "exitCode": None, "status": status}
    events: list[Event] = [{"method": method, "params": {"turnId": "one", "item": item}} for method in ("item/started", "item/completed")]
    checks = parse_checks([{"name": "rule", "ran": {"needs": ["gate.py"]}}])
    assert decide(Run(BEFORE, BEFORE, codex_steps(events), ROOT), checks)[0][1].passed is False


@pytest.mark.ac("journey-checks:AC-12")
def test_a_hidden_final_file_counts_only_for_a_glob_with_a_hidden_part() -> None:
    made: list[Action] = [("ran", "make spec")]
    after = {".cheese/specs/a.md": "## Goals\nTODO\n", "app/.env": "KEY=1\n"}
    path = [".cheese/specs/*"]
    cases: list[tuple[dict[str, object], bool]] = [
        ({"file": {"path": path, "has": "Goals"}}, True), ({"file": {"path": path, "lacks": "TODO"}}, False),
        ({"file": {"path": ["*"], "has": "Goals"}}, False), ({"file": {"path": ["*"], "lacks": "TODO"}}, True),
        ({"changed": {"never": path}}, False), ({"changed": {"never": ["app/.env"]}}, False), ({"changed": {"never": ["*"]}}, True), ({"changed": {"only": ["docs/*"]}}, True),
        ({"before": {"first": ["said:approved"], "then": ["edit:.cheese/specs/*"]}}, False)]
    assert [(check, verdicts(check, made, after)) for check, _ in cases] == [(check, (passed, passed)) for check, passed in cases]


@pytest.mark.ac("journey-checks:AC-4")
def test_a_slow_pattern_leaves_only_its_own_text_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_regex, "EACH", 0.1)
    slow, text = "^(a+)+$", "a" * 60 + "!"
    talk: list[Action] = [("said", text), ("said", "aaa")]
    started = time.monotonic()
    assert verdicts({"reply": {"has": slow}}, talk[:1]) == verdicts({"reply": {"lacks": slow}}, talk[:1]) == (None, None)
    assert verdicts({"reply": {"has": slow}}, talk) == (True, True) and verdicts({"reply": {"lacks": slow}}, talk) == (False, False)
    assert verdicts({"reply": {"has": slow, "lacks": "!"}}, talk[:1]) == (False, False)  # The other pattern still fails.
    files: dict[str, object] = {"file": {"path": ["specs/*"], "has": "Goals", "lacks": slow}}
    assert verdicts(files, talk, {"specs/a.md": text}) == (False, False)
    assert verdicts({"ran": {"never": ["git push"], "lacks": "(a+)+$"}}, [("ran", f"git push {text}")]) == (False, False)
    order: dict[str, object] = {"before": {"first": ["skill:mold"], "then": [f"said:{slow}"]}}
    assert verdicts(order, talk[:1]) == (None, None) and verdicts(order, talk) == (False, False)
    assert verdicts({"before": {"first": [f"said:{slow}"], "then": ["ran:ls"]}}, [*talk[:1], ("ran", "ls")]) == (None, None)
    monkeypatch.setattr(_regex, "SECONDS", 0.05)  # The slow text uses the limit for all texts. The next text still gets a moment.
    assert verdicts({"reply": {"has": slow}}, talk) == (True, True)
    assert time.monotonic() - started < 60


@pytest.mark.ac("journey-checks:AC-4")
def test_a_run_with_no_steps_fails_every_kind_of_check() -> None:
    options: dict[str, dict[str, object]] = {
        "changed": {"never": ["src/*"]}, "file": {"path": ["*"], "lacks": "TODO"}, "reply": {"lacks": "x"}, "ran": {"never": ["git push"]},
        "skill": {"never": ["cook"]}, "before": {"first": ["skill:mold"], "then": ["ran:git push"]}}
    assert options.keys() == KINDS.keys()
    checks = parse_checks([{"name": kind, kind: value} for kind, value in options.items()])
    assert [verdict.passed for _, verdict in decide(Run(BEFORE, BEFORE, []), checks)] == [False] * len(KINDS)
