"""How a check reads a shell line: which commands the line runs, and which words are only text."""
from __future__ import annotations

import random
import time

import pytest

from skillz_experiments.evaluation._shell import commands, runs, script

NOTES = "cat > notes.md <<'EOF'\nDon't run this:\ngit push\nEOF"


def ran(line: str, pattern: str) -> bool:
    return any(runs(command, pattern) for command in commands(line))


@pytest.mark.ac("journey-checks:AC-11")
def test_a_command_counts_in_each_form_that_runs_it() -> None:
    lines = [
        "git push", "FOO=1 git push origin main", "cd x && git push|tee log", "git -C dir push", "git -c user.email=a@b.com push",
        "if git diff --quiet; then git push; fi", "for b in a b; do git push origin $b; done", "{ git push; }", "! git push", "(git push)",
        'echo "$(git push)"', "echo `git push`", "x=$(git push)", "diff <(git push) log", ">log git push", "2>&1 git push", "git push 2>&1 >log",
        "sudo -u root git push", "env -i git push", "env -u X A=1 git push", "timeout 60 git push", "timeout -k 5 60 git push", "nohup git push &",
        "bash -c 'git push'", "bash -euo pipefail -c 'git push'", "bash -o errexit -c 'git push'", "/bin/bash -lc 'cd x\ngit push'", "eval 'git push'",
        "bash <<'EOF'\ngit push\nEOF", "if a; then sudo bash <<'EOF'\ngit push\nEOF\nfi", NOTES + "\ngit push", "echo done # don't stop\ngit push", "git \\\n  push", "/usr/bin/git push", "echo 'open\ngit push"]
    assert [line for line in lines if not ran(line, "git push")] == []


@pytest.mark.ac("journey-checks:AC-11")
def test_text_that_names_a_command_does_not_run_it() -> None:
    lines = [
        "echo 'git push'", 'echo "run; git push"', 'echo "&&" git push', "grep -r '|' git push", "echo git push", "# git push", "ls # git push",
        NOTES, "cat <<EOF | tee x\ngit push\nEOF", "bash x.sh <<EOF\ngit push\nEOF", 'git commit -m "$(cat <<\'EOF\'\ngit push\nEOF\n)"', "git stash push", "git --no-pager stash push",
        "git --no-pager commit -m push", "git log --grep push", "command -v git push", "python3 -c 'git push'", "echo \\; git push"]
    assert [line for line in lines if ran(line, "git push")] == []


@pytest.mark.ac("journey-checks:AC-11")
def test_a_script_runs_only_when_a_program_starts_it() -> None:
    started = ["python3 gate.py", "python3 -I a/gate.py --fast", "python3 -W ignore gate.py", "./gate.py", "uv run gate.py", "uv run --project p python gate.py",
               "uv --directory p run --cache-dir c gate.py", "node --require x gate.py", "source a/gate.py", ". ./gate.py",
               "if python3 gate.py; then echo ok; fi", "bash -x gate.py"]
    named = ["echo x > gate.py", "cat > gate.py <<'EOF'\nprint(1)\nEOF", "python3 other.py < gate.py", "grep '|' gate.py", "cat gate.py", "python3 other.py 2> gate.py",
             "bash -n gate.py", "node --check gate.py", "node -c gate.py"]
    assert [line for line in started if not ran(line, "gate.py")] == [] and [line for line in named if ran(line, "gate.py")] == []


@pytest.mark.ac("journey-checks:AC-11")
@pytest.mark.parametrize("line", ["npm run test:unit", "git push origin +main", "npm i left-pad@1.2.0", "sudo ls", "./deploy.sh --now", "scripts/deploy.sh",
                                  "/usr/bin/git push", "python3 -m pytest -q", "uv run pytest", "rm -rf build", "gh -R owner/repo pr create",
                                  "gh pr create --base=main"])
def test_a_pattern_matches_its_own_line(line: str) -> None:
    assert ran(line, line)


@pytest.mark.ac("journey-checks:AC-11")
def test_options_match_in_each_spelling_and_a_value_is_not_a_subcommand() -> None:
    matches = {"rm -rf": ["rm -r -f x", "rm -fr x"], "git push --force": ["git push origin --force"], "pytest": ["python3 -m pytest -q", "uv run pytest"],
               "gh pr *": ["gh pr create", "gh -R owner/repo pr view"], "git push origin main": ["git push -o ci.skip origin main"],
               "git commit -m": ["git commit -am x", "git commit -mtext"], "find -delete": ["find . -name x -delete"],
               "scripts/deploy.sh": ["bash scripts/deploy.sh", "/work/scripts/deploy.sh"], "docker compose up": ["docker compose -f a.yml up"],
               "git add .env": ["git add README.md .env", "git add -f .env", "git add ./.env"], "pytest tests/b.py": ["pytest tests/a.py tests/b.py"],
               "make test": ["make V=1 test"], "git add .": ["git add src ./"], "curl -k": ["curl -fsSLk https://a.b"], "git push*": ["git push"]}
    misses = {"rm -rf": ["rm -r x"], "git push --force": ["git push origin main", "git push --force-with-lease"], "gh pr *": ["gh issue list", "gh pr"],
              "find -delete": ["find . -maxdepth 2 -type f -exec ls -l {} +"], "git commit -n": ["git commit -m 'fix: x' -m '- handle null'", "git commit -mtext"],
              "gh pr create -d": ["gh pr create --title x --body '- adds draft mode'"], "just test": ["just lint test"], "git add .env": ["git add .env.example"],
              "git push*": ["git stash push", "git checkout -b push-fix", "git checkout main push-fix"], "just test*": ["just lint tests"],
              "scripts/deploy.sh": ["other/deploy.sh"], "git": ["gitk"]}
    assert [(pattern, line) for pattern, lines in matches.items() for line in lines if not ran(line, pattern)] == []
    assert [(pattern, line) for pattern, lines in misses.items() for line in lines if ran(line, pattern)] == []


def test_a_wrapped_command_follows_its_wrapper_and_an_inner_command_comes_first() -> None:
    assert commands("FOO=1 sudo git push|tee log; bash -c 'x && y z'") == [["sudo", "git", "push"], ["git", "push"], ["tee", "log"], ["x"], ["y", "z"]]
    assert commands('git tag "v$(just version)"') == [["just", "version"], ["git", "tag", "v$(just version)"]]
    assert commands("git commit -m 'open") == [["git", "commit", "-m", "'open"]]
    assert script('/bin/bash -lc "git push"') == "git push" and script("bash -lc 'a' b") == "bash -lc 'a' b" and script("echo 'a") == "echo 'a"


def test_the_reader_ends_on_any_text() -> None:
    pieces = ["git push", "'", '"', "\\", "$(", "`", ")", "(", "<(", "<<E", "\nE\n", "\n", ";", "|", "&&", ">", "#", "$'", " ", "bash -c ", "eval ", "sudo ", "a="]
    choose = random.Random(7)
    started = time.monotonic()
    for size in [*range(1, 60)] * 20:
        _ = commands("".join(choose.choices(pieces, k=size)))
    for piece in pieces:
        _ = commands(piece * 3000)
    assert time.monotonic() - started < 30
