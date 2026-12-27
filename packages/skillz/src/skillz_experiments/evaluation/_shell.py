"""Split a shell line into plain commands with the standard library, and match them by words.

This is not a shell parser. It does not expand aliases, variables, or `xargs`, and it does not read scripts.
Keep it small: a rule that needs more belongs to the judge.
"""
from __future__ import annotations

import re
import shlex
from fnmatch import fnmatchcase
from posixpath import basename

_OPERATORS = "();<>|&\n"
_PREFIXES = frozenset({"sudo", "env", "command", "time", "exec", "nohup"})
_SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
_PYTHON = re.compile(r"python[\d.]*")
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
_NESTED = 3  # How deep `bash -c` text inside `bash -c` text is read.


def _tokens(text: str) -> list[str]:
    lexer = shlex.shlex(text.replace("\\\n", " "), posix=True, punctuation_chars=_OPERATORS)
    lexer.whitespace = lexer.whitespace.replace("\n", "")  # A new line ends a command.
    lexer.commenters = lexer.commenters.replace("#", "")  # A `#` can sit inside a word, such as `issue#3`.
    try:
        return list(lexer)
    except ValueError:  # An open quote. Fall back to words, so the line still counts.
        return [token for token in re.split(rf"([{_OPERATORS}]+)|\s", text) if token]


def _plain(words: list[str], depth: int) -> list[list[str]]:
    """Drop the prefixes of one command, and open `bash -c TEXT` and `python3 FILE`."""
    while words and (words[0] in _PREFIXES or _ASSIGNMENT.match(words[0])):
        words = words[1:]
    if not words:
        return []
    name, options = basename(words[0]), 1
    while options < len(words) and words[options].startswith("-"):
        options += 1
    flags, rest = words[1:options], words[options:]
    if name in _SHELLS and rest and any("c" in flag for flag in flags):
        return commands(rest[0], depth + 1) if depth < _NESTED else []
    if rest and (name in _SHELLS or (_PYTHON.fullmatch(name) and "-c" not in flags)):
        return [[basename(rest[0]), *rest[1:]]]
    return [[name, *words[1:]]]


def commands(text: str, depth: int = 0) -> list[list[str]]:
    """Return the words of each command. `bash -c TEXT` gives the commands of TEXT; `python3 x.pyz` gives `x.pyz`."""
    found: list[list[str]] = [[]]
    for token in _tokens(text):
        if token and set(token) <= set(_OPERATORS):
            found.append([])
        elif token:
            found[-1].append(token)
    return [command for words in found for command in _plain(words, depth)]


def _has_option(option: str, arguments: list[str]) -> bool:
    if option.startswith("--"):
        return any(word.split("=", 1)[0] == option for word in arguments)
    return any(word.startswith("-") and not word.startswith("--") and option[1:] in word for word in arguments)


def runs(command: list[str], pattern: str) -> bool:
    """Match a command with words such as `git push --force`. Each plain word can be a glob.

    The plain words must follow the program in order. An option can sit anywhere. An option before the first plain word
    can take one value, so `git -C dir push` matches `git push` and `git stash push` does not.
    """
    program, *words = pattern.split()
    if not fnmatchcase(command[0], program):
        return False
    arguments = command[1:]
    if not all(_has_option(word, arguments) for word in words if word.startswith("-")):
        return False
    plain = [word for word in words if not word.startswith("-")]
    if not plain:
        return True
    places = [place for place, word in enumerate(arguments) if not word.startswith("-")]
    for skipped, place in enumerate(places):
        if skipped > place - skipped:  # More plain words than options come first, so this word is not the subcommand.
            return False
        following = [arguments[index] for index in places[skipped:skipped + len(plain)]]
        if len(following) == len(plain) and all(map(fnmatchcase, following, plain)):
            return True
    return False
