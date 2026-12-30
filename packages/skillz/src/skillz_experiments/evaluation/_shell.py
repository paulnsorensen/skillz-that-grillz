"""Read a shell line into the commands that it runs. `_words.py` matches a command with the words of a check.

This reads the text of a line. It is not a shell: it does not follow variables, aliases, functions, `xargs`, or script files.
A rule that needs more belongs to the judge or to a gate file.
"""
from __future__ import annotations

import re
import shlex
from itertools import dropwhile
from posixpath import basename
from typing import NamedTuple

from skillz_experiments.evaluation._words import ASSIGNMENT, flags_of

_BLANK = re.compile(r"(?:[ \t\r]|\\\n)+")
_REDIRECT = re.compile(r"(?:\d+|&)?(<<<|<<-?|<>|[<>]&|>>|>\||[<>])(?!\()")
_CONTROL = re.compile(r"&&|\|\||\|&|[;&|()\n]")
_BREAK = re.compile(r"(?:\s+|#[^\n]*\n)+")
_PLAIN = re.compile(r"""[^\s;&|()<>'"\\$`]+""")
_QUOTED = re.compile(r'[^"\\$`]+')
_ANSI = re.compile(r"\$'((?:\\.|[^'\\])*)'", re.DOTALL)
_ESCAPE = re.compile(r"\\(?:x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|([0-7]{1,3})|(.))", re.DOTALL)
_ESCAPED = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", "e": "\x1b", "E": "\x1b",
            "\\": "\\", "'": "'", '"': '"', "?": "?"}
_STOPS, _STRAY = frozenset(" \t\r\n;&|()<>"), re.compile(r"[;&|<>(]")
_DEPTH = 8  # How deep a command inside a command is read. The agent writes the text, so the depth needs a limit.

_OPENS, _BRANCHES = frozenset({"if", "{", "for", "while", "until", "case"}), frozenset({"then", "elif", "else"})
_CLOSES = frozenset({"fi", "}", "done", "esac"})
_KEYWORDS = (_OPENS | _BRANCHES | _CLOSES | {"do", "!"}) - {"for", "case"}  # The words that are not part of a command.
_SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
_PYTHON = re.compile(r"python[\d.]*")
# The programs that run the command in their arguments, each with its options that take a value.
_WRAPPERS = {program: frozenset(options.split()) for program, options in {
    "sudo": "-u -g -h -p -C -D -R -T -U -r -t --user --group --host --prompt --chdir", "env": "-u -C --unset --chdir",
    "timeout": "-k -s --kill-after --signal", "nice": "-n --adjustment", "time": "-f -o --format --output", "exec": "-a",
    "command": "", "nohup": "", "source": "", ".": "", "python": "-W -X", "shell": "-o -O --rcfile --init-file",
    "node": "-r -C --require --import --loader --conditions",
    "uv run": "-p -w --python --with --with-editable --with-requirements --project --directory --package --extra --group --index-url "
              + "--only-group --no-group --env-file --index --default-index --cache-dir --config-file"}.items()}
# The options that run no script: they take code text, check the syntax, or only print an answer.
_NO_SCRIPT = {program: frozenset(["--help", "--version", *options.split()]) for program, options in (dict.fromkeys(_WRAPPERS, "") | {
    "python": "-c -V -h -?", "node": "-c -e -p -v -h --check --eval --print", "shell": "-n", "command": "-v -V",
    "sudo": "-l -v -V -e --list --validate --edit"}).items()}


class Command(NamedTuple):
    """The words of one command. `certain` is False when the line can skip it: after `||`, or in a branch of an `if`."""

    words: list[str]
    certain: bool = True


def _unescape(match: re.Match[str]) -> str:
    """Return the character of one escape inside `$'...'`."""
    if match[5]:
        return _ESCAPED.get(match[5], match[0])
    code = int(match[4], 8) if match[4] else int(match[1] or match[2] or match[3], 16)
    return chr(code) if code < 0x110000 else ""


class _Reader:
    """Read shell text into commands. The words have no quotes.

    A redirect with its target, a comment, and the text of a here-document are not words. A command inside `$(...)`,
    backticks, or parentheses is a command of its own, before the command that uses it.
    """

    def __init__(self, text: str, certain: bool = True) -> None:
        self.text: str = text
        self.at: int = 0
        self.found: list[Command] = []
        self.open_quote: bool = False
        self.certain: bool = certain  # Whether the line surely reaches the command at this place.
        self.blocks: list[bool] = [certain]  # The same for the next command of each open block, the innermost last.
        # The pattern of the end word, whether that word has quotes, and the command of each here-document that starts on this line.
        self.documents: list[tuple[str, bool, Command]] = []

    def _take(self, pattern: re.Pattern[str]) -> re.Match[str] | None:
        if match := pattern.match(self.text, self.at):
            self.at = match.end()
        return match

    def read(self, close: str = "", depth: int = 0) -> None:
        """Read commands up to `close`, or to the end of the text."""
        certain, blocks = self.certain, self.blocks
        self.blocks = [certain]
        words: list[str] = []
        redirect = ""  # The redirect that takes the next word.
        while self.at < len(self.text):
            start = self.at
            if self.text[start] == close:
                self.at += 1
                break
            if self._take(_BLANK):
                continue
            if self.text[start] == "#":
                self.at = self._find("\n")
            elif match := self._take(_REDIRECT):
                redirect = str(match[1])
            elif match := self._take(_CONTROL):
                self.found.append(Command(words, self.certain))
                if match[0] == "\n":
                    self._skip(depth)
                elif match[0] == "(" and depth < _DEPTH:
                    self.read(")", depth + 1)
                self._next(match[0], bool(self.documents))
                words, redirect = [], ""
            else:
                word = self._word(close, depth)
                self.at = max(self.at, start + 1)
                if redirect in ("<<", "<<-"):
                    quoted, tabs = any(mark in self.text[start:self.at] for mark in "'\"\\"), r"\t*" * (redirect == "<<-")
                    self.documents.append((tabs + re.escape(word), quoted, Command(words, self.certain)))
                elif not redirect:
                    if not words:
                        self._keyword(word)
                    if words or word not in _KEYWORDS:
                        words.append(word)
                redirect = ""
        self.found.append(Command(words, self.certain))
        self.certain, self.blocks = certain, blocks

    def _next(self, operator: str, waits: bool) -> None:
        """Set whether the line surely reaches the command after `operator`. `waits` tells that a here-document starts below."""
        if operator not in ("|", "|&", "("):
            self.certain = self.blocks[-1] and operator != "||"
        if operator in ("&&", "||", "|", "|&") and not waits:  # The line goes on after a line break.
            _ = self._take(_BREAK)

    def _keyword(self, word: str) -> None:
        """Follow the blocks of the line. The first word of a command can open or close one, or start a branch."""
        if word in _OPENS:
            self.blocks.append(self.certain and word != "case")
        elif word in _BRANCHES:
            self.certain = self.blocks[-1] = False
        elif word in _CLOSES and len(self.blocks) > 1:
            self.certain = self.blocks.pop()

    def expand(self, depth: int) -> None:
        """Read only the commands inside the text of a here-document, where a quote is plain text."""
        while self.at < len(self.text):
            if self.text[self.at] == "\\":
                self.at += 2
            elif not self._substitution(("$(",), depth):
                self.at += 1

    def _find(self, mark: str) -> int:
        found = self.text.find(mark, self.at)
        return len(self.text) if found < 0 else found

    def _skip(self, depth: int) -> None:
        """Move past the here-documents that start on this line.

        A here-document of a shell with no script is a script, so read it. The shell runs each `$(...)` in another one too,
        unless its end word has quotes.
        """
        documents, self.documents = self.documents, []
        for end, quoted, command in documents:
            match = re.compile(rf"^{end}$", re.MULTILINE).search(self.text, self.at)
            body = self.text[self.at:match.start() if match else len(self.text)]
            self.at = min(match.end() + 1, len(self.text)) if match else len(self.text)
            inner = _Reader(body, command.certain)
            if depth < _DEPTH and any(map(_reads_script, _readings(command, depth))):
                inner.read(depth=depth + 1)
            elif not quoted:
                inner.expand(depth + 1)
            self.found.extend(inner.found)

    def _word(self, close: str, depth: int) -> str:
        parts: list[str] = []
        while self.at < len(self.text):
            start, char = self.at, self.text[self.at]
            if char == close:
                break
            if match := self._take(_PLAIN):
                parts.append(match[0])
            elif self._substitution(("$(", "<(", ">("), depth):
                parts.append(self.text[start:self.at])
            elif char == "(" and depth < _DEPTH and ASSIGNMENT.fullmatch("".join(parts)):  # An array holds words, not commands.
                self.at += 1
                while self.at < len(self.text) and self.text[self.at] != ")":
                    _ = self._take(_BREAK) or self._word(")", depth + 1) or self._take(_STRAY)
                self.at += 1
            elif char in _STOPS:
                break
            elif char == "\\":
                self.at += 2
                parts.append(self.text[start + 1:start + 2].strip("\n"))
            elif char == "'":
                self.at += 1
                end = self._find("'")
                self.open_quote |= end == len(self.text)
                parts.append(self.text[self.at:end])
                self.at = end + 1
            elif match := self._take(_ANSI):
                parts.append(_ESCAPE.sub(_unescape, match[1]))
            elif char == '"':
                self.at += 1
                parts.append(self._double(depth))
            else:
                self.at += 1
                parts.append(char)
        return "".join(parts)

    def _double(self, depth: int) -> str:
        """Read the text of a double quote up to its end, with the commands inside it."""
        parts: list[str] = []
        while self.at < len(self.text):
            start, char = self.at, self.text[self.at]
            if match := self._take(_QUOTED):
                parts.append(match[0])
            elif char == '"':
                self.at += 1
                return "".join(parts)
            elif self._substitution(("$(",), depth):
                parts.append(self.text[start:self.at])
            else:
                self.at += 2 if char == "\\" else 1
                pair = self.text[start:self.at]
                parts.append(pair[1:].strip("\n") if pair[:1] == "\\" and pair[1:] in ('"', "\\", "$", "`", "\n") else pair)
        self.open_quote = True
        return "".join(parts)

    def _substitution(self, starts: tuple[str, ...], depth: int) -> bool:
        """Read `$(...)`, backticks, or `<(...)` at this place. Return whether there is one."""
        tick = self.text[self.at] == "`"
        if depth >= _DEPTH or not (tick or self.text.startswith(starts, self.at)):
            return False
        self.at += 1 if tick else 2
        self.read("`" if tick else ")", depth + 1)
        return True


def _options(words: list[str], valued: frozenset[str]) -> tuple[set[str], list[str]]:
    """Return the options before the first plain word, and the words after them."""
    options: set[str] = set()
    at = 0
    while at < len(words) and len(words[at]) > 1 and words[at].startswith("-"):
        at += 1
        if words[at - 1] == "--":
            break
        found, takes = flags_of(words[at - 1], valued)
        options.update(found)
        at += takes
    return options, words[at:]


def _reads_script(command: Command) -> bool:
    """Return whether the command is a shell that runs the text of its here-document."""
    options, script = _options(command.words[1:], _WRAPPERS["shell"])
    return (basename(command.words[0]) in _SHELLS and (script[:1] in ([], ["-"]) or "-s" in options)
            and not options & _NO_SCRIPT["shell"])


def _readings(command: Command, depth: int, single: bool = False) -> list[Command]:
    """Return the command as written, then the command that it wraps. A shell with `-c TEXT` gives only the commands of TEXT."""
    words, certain = command
    words = list(dropwhile(lambda word: word in _KEYWORDS or ASSIGNMENT.match(word) is not None, words))
    if not words:
        return []
    command = Command(words, certain)
    name, rest = basename(words[0]), words[1:]
    if name == "eval" and depth < _DEPTH:
        return commands(" ".join(rest), depth + 1, certain, single)
    if name == "uv" and (after := _options(rest, _WRAPPERS["uv run"])[1])[:1] == ["run"]:
        name, rest = "uv run", after[1:]
    name = "shell" if name in _SHELLS else "python" if _PYTHON.fullmatch(name) else name
    if name not in _WRAPPERS or depth >= _DEPTH:
        return [command]
    options, rest = _options(rest, _WRAPPERS[name])
    if options & _NO_SCRIPT[name]:
        return [command]
    if name == "shell" and "-c" in options and rest:
        return commands(rest[0], depth + 1, certain, single)
    return [command, *_readings(Command(rest[1:] if name == "timeout" else rest, certain), depth + 1, single)]


def commands(text: str, depth: int = 0, certain: bool = True, single: bool = False) -> list[Command]:
    """Return each command in order, including wrapped commands. With `single`, skip lines with mixed output sources."""
    reader = _Reader(text, certain)
    reader.read(depth=depth)
    found = reader.found
    if reader.open_quote:  # The quotes do not pair, so read plain words. Then a command after the open quote still counts.
        found = [Command(part.split(), False) for part in re.split(r"[;&|()\n]+", text)]
    if single and sum(any(not ASSIGNMENT.match(word) for word in command.words) for command in found) != 1:
        return []
    return [reading for command in found for reading in _readings(command, depth, single)]


def script(line: str) -> str:
    """Return TEXT of a line that is only `bash -lc TEXT`, which is how Codex logs a command. Return any other line as it is."""
    try:
        words = shlex.split(line)
    except ValueError:
        return line
    return words[2] if len(words) == 3 and basename(words[0]) in _SHELLS and words[1] in ("-c", "-lc") else line