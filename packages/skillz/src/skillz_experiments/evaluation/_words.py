"""Match one command of a shell line with the words of a check, such as `git push --force`."""
from __future__ import annotations

import re
from collections.abc import Sequence
from fnmatch import fnmatchcase
from posixpath import basename, normpath

ASSIGNMENT = re.compile(r"[A-Za-z_]\w*\+?=")
_PATH = re.compile(r"[./]")
_LONG, _GROUP = 5, 7  # A pattern option over `_LONG` characters is one name. A word over `_GROUP` is not a group such as `-fsSLk`.
_BRACES, _BRACED, _MADE = re.compile(r"\{([^{},]*(?:,[^{},]*)+)\}"), 500, 100
# The options of a program, or of its subcommand, that take a value which can look like a flag or a subcommand.
_MESSAGE, _BODY = "-m --message -F --file", "-t --title -b --body -F --body-file"
_VALUES = {command: frozenset(options.split()) for command, options in {
    "git": "-C -c --git-dir --work-tree --namespace --config-env", "git commit": _MESSAGE + " -C -c --author --date",
    "git merge": _MESSAGE, "git tag": _MESSAGE, "git stash": "-m --message",
    "gh": "-R --repo", "gh pr": _BODY, "gh issue": _BODY, "gh release": "-t --title -n --notes -F --notes-file"}.items()}


def flags_of(word: str, valued: frozenset[str]) -> tuple[list[str], bool]:
    """Return the options in one word, and whether the last one takes the next word as its value.

    `-euo` gives `-e`, `-u`, and `-o`. When `-k` takes a value, `-xk5s` gives `-x` and `-k`, because `5s` is that value.
    """
    if word.startswith("--"):
        return [word.split("=", 1)[0]], word in valued
    letters = [f"-{letter}" for letter in word[1:]]
    end = next((place for place, letter in enumerate(letters, 1) if letter in valued), 0)
    return letters[:end or None], end == len(letters)


def braces(word: str) -> list[str]:
    """Return the words that the shell makes from `a/{b,c}`. The agent writes the text, so its length and the count have a limit."""
    words = [word]
    while len(word) <= _BRACED and len(words) <= _MADE and _BRACES.search(words[0]):
        split = [_BRACES.split(item, maxsplit=1) for item in words]  # Each word has its braces in the same order.
        words = [before + part + after for before, group, after in split for part in group.split(",")]
    return words

def _letters(word: str) -> str:
    """Return the short options in a word. A longer word, such as `-maxdepth` or `-mtext`, gives only its first letter."""
    match = re.match(r"-([A-Za-z0-9]+)", word)
    return "" if match is None else match[1] if len(word) <= _GROUP and match[0] == word else match[1][0]


def _has_option(option: str, arguments: Sequence[str]) -> bool:
    if option in arguments or any(word.split("=", 1)[0] == option for word in arguments):
        return True
    # Two dashes, or a long name such as `-delete`, must match in full. So must a lone `-`, which has no letter.
    return not option.startswith("--") and 1 < len(option) <= _LONG and set(option[1:]) <= set("".join(map(_letters, arguments)))


def _same(word: str, pattern: str) -> bool:
    """Match one plain word. `./.env` and `.env` are the same path."""
    return fnmatchcase(word, pattern) or (word != "" and fnmatchcase(normpath(word), normpath(pattern)))


def _own(program: str, arguments: Sequence[str], options: Sequence[str]) -> list[str]:
    """Return the arguments without the known values of options, such as a commit message or the folder of `git -C`.

    An option that the rule names in `options` keeps its value, so a rule can name both.
    """
    kept: list[str] = []
    valued, subcommand, takes = _VALUES.get(program, frozenset[str]()), "", False
    for place, word in enumerate(arguments):
        if takes:
            takes = False
        elif word == "--":
            return [*kept, *arguments[place:]]
        elif len(word) < 2 or not word.startswith("-"):
            kept.append(word)
            if not subcommand:
                subcommand = word
                valued = _VALUES.get(f"{program} {word}", frozenset[str]())
        else:
            found, takes = flags_of(word, valued)
            named = found[-1] in {flag for option in options for flag in flags_of(option, valued)[0]}
            takes = takes and not named
            kept.append(word if named or word.startswith("--") else word[:len(found) + 1])
    return kept


def runs(command: Sequence[str], pattern: str) -> bool:
    """Match a command with words such as `git push --force`. Each plain word can be a glob.

    An option can sit anywhere before `--`, and `-rf` also matches `-r -f`. The plain words must follow the program in order.
    Between them only an option with the word after it or `NAME=value` can sit, so `git -C dir push` matches `git push` and
    `git stash push` does not. A word with `/` or `.` is a path and can sit at any later place, so `git add a.txt .env` matches
    `git add .env`.
    """
    program, *words = pattern.split()
    name = basename(command[0])
    options, plain = [word for word in words if word.startswith("-")], [word for word in words if not word.startswith("-")]
    arguments = _own(name, command[1:], options)
    # A word after `--` is not an option of the command, unless the rule has `--` too.
    end = arguments.index("--") if "--" in arguments and "--" not in options else len(arguments)
    # A program with a path matches the end of the path that ran.
    ran = (fnmatchcase(f"/{normpath(command[0])}", f"*/{normpath(program).lstrip('/')}") if "/" in program
           else fnmatchcase(name, program))
    if not ran or not all(_has_option(option, arguments[:end]) for option in options):
        return False
    matched, value = 0, False  # `value` tells whether the next word can be the value of an option.
    for word in arguments:
        if matched == len(plain):
            break
        if word.startswith("-"):
            value = word != "--" and "=" not in word and (name != "git" or matched > 0 or word in _VALUES["git"])
        elif _same(word, plain[matched]):
            matched, value = matched + 1, False
        elif value or ASSIGNMENT.match(word) or _PATH.search(plain[matched]):
            value = False
        else:
            return False
    return matched == len(plain)
