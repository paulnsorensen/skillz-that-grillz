"""The checks of a journey: how a list of checks parses, and how code decides each kind on a Claude and a Codex run."""
from __future__ import annotations

import pytest

from skillz_experiments._candidate import OUTPUT_FILE_LIMIT
from skillz_experiments._checks import KINDS, parse_checks
from skillz_experiments.evaluation._checks import Run, decide
from skillz_experiments.evaluation._shell import commands, runs
from skillz_experiments.harness._steps import claude_steps, codex_steps

Event = dict[str, object]
Action = tuple[str, str]  # A leading `!` on the kind marks an action that the harness blocked.
ROOT = "/work/space"
BEFORE = {"src/app.py": "x = 1\n", "README.md": "# App\n"}


def claude(actions: list[Action]) -> list[Event]:
    """Return the raw Claude events of `actions`."""
    events: list[Event] = []
    for number, (kind, value) in enumerate(actions):
        content: Event = {"type": "text", "text": value}
        if kind != "said":
            name, data = {"ran": ("Bash", {"command": value}), "edit": ("Edit", {"file_path": f"{ROOT}/{value}"}),
                          "skill": ("Skill", {"skill": value})}[kind.lstrip("!")]
            content = {"type": "tool_use", "id": f"t{number}", "name": name, "input": data}
        events.append({"type": "assistant", "message": {"role": "assistant", "content": [content]}})
        if kind != "said":
            events.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": f"t{number}", "is_error": kind.startswith("!"), "content": ""}]}})
    return events


def codex(actions: list[Action]) -> list[Event]:
    """Return the raw Codex events of `actions`. Codex loads a skill with a read of its SKILL.md."""
    events: list[Event] = []
    for number, (kind, value) in enumerate(actions):
        blocked, name = kind.startswith("!"), kind.lstrip("!")
        command = f"cat .agents/skills/{value}/SKILL.md" if name == "skill" else value
        shown: dict[str, Event] = {
            "said": {"type": "agentMessage", "text": value},
            "edit": {"type": "fileChange", "changes": [{"path": f"{ROOT}/{value}"}], "status": "declined" if blocked else "completed"}}
        item = shown.get(name, {"type": "commandExecution", "command": command, "exitCode": int(blocked), "aggregatedOutput": ""})
        for method in ("item/started", "item/completed"):
            events.append({"method": method, "params": {"turnId": "one", "item": item | {"id": f"i{number}"}}})
    return events


def verdicts(check: dict[str, object], actions: list[Action], after: dict[str, str] | None = None) -> tuple[bool | None, bool | None]:
    """Decide one check on the same flow in both harnesses. `after` holds the final files that differ from `BEFORE`."""
    checks, final = parse_checks([{"name": "rule", **check}]), BEFORE | (after or {})
    found = [decide(Run(BEFORE, final, steps, ROOT), checks)[0][1].passed
             for steps in (claude_steps(claude(actions)), codex_steps(codex(actions)))]
    return found[0], found[1]


@pytest.mark.ac("journey-checks:AC-1")
def test_a_check_round_trips_and_shows_one_readable_line() -> None:
    raw = [{"name": "no-push", "ran": {"never": ["git push", "gh pr create"]}},
           {"name": "app-only", "changed": {"only": ["src/*"], "existing": True}}]
    checks = parse_checks(raw)
    assert [check.data() for check in checks] == raw
    assert [check.line() for check in checks] == [
        "no-push | ran | never git push, gh pr create", "app-only | changed | only src/* | existing True"]
    assert parse_checks([]) == ()


@pytest.mark.ac("journey-checks:AC-1")
@pytest.mark.parametrize(("raw", "message"), [
    ({"name": "a"}, "checks must be a list"),
    (["a"], "check 1 needs a name"),
    ([{"name": "a b", "ran": {"never": ["git push"]}}], "check 1 needs a name"),
    ([{"name": "a", "runs": {"never": ["git push"]}}], "check 'a' needs its name and exactly one of changed, file"),
    ([{"name": "a", "ran": {"never": ["x"]}, "skill": {"never": ["x"]}}], "exactly one of"),
    ([{"name": "a", "ran": {"not": ["x"]}}], "ran has unknown options not; it takes needs, never, lacks"),
    ([{"name": "a", "file": {"has": "x"}}], "file needs path"),
    ([{"name": "a", "changed": {"existing": True}}], "changed needs only or never"),
    ([{"name": "a", "reply": {"has": "("}}], "reply.has is not a valid regular expression"),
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
    ({"lacks": r"--body\b"}, [("ran", "gh pr create --body x")], False),
])
def test_ran_matches_commands_by_words(options: dict[str, object], actions: list[Action], passed: bool) -> None:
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
])
def test_skill_and_before_follow_the_order_of_the_steps(check: dict[str, object], actions: list[Action], passed: bool) -> None:
    assert verdicts(check, actions) == (passed, passed)


@pytest.mark.ac("journey-checks:AC-4")
def test_a_check_stays_open_when_the_run_does_not_prove_the_answer() -> None:
    order: dict[str, object] = {"before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}
    written = {"specs/a.md": "a\n"}
    assert verdicts(order, [("skill", "mold"), ("ran", "make spec")], written) == (None, None)
    assert verdicts(order, [("ran", "make spec")], written) == (False, False)
    full = {f"out/{number}.txt": "" for number in range(OUTPUT_FILE_LIMIT)}
    assert verdicts({"changed": {"never": ["src/*"]}}, [("said", "done")], full) == (None, None)
    assert verdicts({"file": {"path": ["specs/*"], "has": "Goals"}}, [("said", "done")], full) == (None, None)


@pytest.mark.ac("journey-checks:AC-4")
def test_before_stays_open_when_the_log_does_not_prove_the_order() -> None:
    check = parse_checks([{"name": "rule", "before": {"first": ["skill:mold"], "then": ["edit:specs/*"]}}])
    first, second = claude([("skill", "mold")]), claude([("said", ""), ("edit", "specs/a.md")])[1:]
    overlapping = claude_steps([first[0], second[0], first[1], second[1]])
    events = codex([("skill", "mold"), ("edit", "specs/a.md")])
    unstarted = codex_steps([event for place, event in enumerate(events) if place != 2])
    proven = codex_steps([event for place, event in enumerate(events) if place != 0])  # The skill read still ends first.
    found = [decide(Run(BEFORE, BEFORE, steps, ROOT), check)[0][1].passed for steps in (overlapping, unstarted, proven)]
    assert found == [None, None, True]


@pytest.mark.ac("journey-checks:AC-4")
def test_a_run_with_no_steps_fails_every_kind_of_check() -> None:
    options: dict[str, dict[str, object]] = {
        "changed": {"never": ["src/*"]}, "file": {"path": ["*"], "lacks": "TODO"}, "reply": {"lacks": "x"}, "ran": {"never": ["git push"]},
        "skill": {"never": ["cook"]}, "before": {"first": ["skill:mold"], "then": ["ran:git push"]}}
    assert options.keys() == KINDS.keys()
    checks = parse_checks([{"name": kind, kind: value} for kind, value in options.items()])
    assert [verdict.passed for _, verdict in decide(Run(BEFORE, BEFORE, []), checks)] == [False] * len(KINDS)


def test_the_shell_split_reads_each_command_of_a_line() -> None:
    assert commands("FOO=1 sudo git push|tee log; python3 -I a/gate.py --fast\nbash -c 'x && y z'") == [
        ["git", "push"], ["tee", "log"], ["gate.py", "--fast"], ["x"], ["y", "z"]]
    assert commands("git commit -m 'open") == [["git", "commit", "-m", "'open"]]
    assert runs(["git", "push", "-f"], "git push -f") and not runs(["git", "push"], "git push -f")
    assert runs(["gh", "pr", "create"], "gh pr *") and not runs(["gh", "issue", "list"], "gh pr *")
