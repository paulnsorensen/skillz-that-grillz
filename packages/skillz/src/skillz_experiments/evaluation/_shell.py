"""Read a shell line into the commands that it runs, and match them by words.

This reads the text of a line. It is not a shell: it does not follow variables, aliases, functions, `xargs`, or script files.
A rule that needs more belongs to the judge or to a gate file.
"""
from __future__ import annotations

import re
import shlex
from fnmatch import fnmatchcase
from posixpath import basename, normpath

_BLANK = re.compile(r"(?:[ \t\r]|\\\n)+")
_REDIRECT = re.compile(r"(?:\d+|&)?(<<<|<<-?|<>|[<>]&|>>|>\||[<>])(?!\()")
_CONTROL = re.compile(r"&&|\|\||[;&|()\n]")
_PLAIN = re.compile(r"""[^\s;&|()<>'"\\$`]+""")
_QUOTED = re.compile(r'[^"\\$`]+')
_ANSI = re.compile(r"\$'((?:\\.|[^'\\])*)'", re.DOTALL)
_STOPS = frozenset(" \t\r\n;&|()<>")
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*\+?=")
_PATH = re.compile(r"[./]")
_LONG, _GROUP = 5, 7  # A pattern option over `_LONG` characters is one name. A word over `_GROUP` is not a group such as `-fsSLk`.
_DEPTH = 8  # How deep a command inside a command is read. The agent writes the text, so the depth needs a limit.

_KEYWORDS = frozenset({"if", "then", "elif", "else", "while", "until", "do", "!", "{"})
_SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
_PYTHON = re.compile(r"python[\d.]*")
# The programs that run the command in their arguments, each with its options that take a separate value.
_WRAPPERS = {program: frozenset(options.split()) for program, options in {
    "sudo": "-u -g -h -p -C -D -R -T -U -r -t --user --group --host --prompt --chdir", "env": "-u -C --unset --chdir",
    "timeout": "-k -s --kill-after --signal", "nice": "-n --adjustment", "time": "-f -o --format --output", "exec": "-a",
    "command": "", "nohup": "", "source": "", ".": "", "python": "-W -X", "shell": "-o -O --rcfile --init-file",
    "node": "-r -C --require --import --loader --conditions",
    "uv run": "-p -w --python --with --with-editable --with-requirements --project --directory --package --extra --group "
              + "--only-group --no-group --env-file --index --default-index --cache-dir --config-file"}.items()}
# The option letters that run no script: they take code text, check the syntax, or ask about a command.
_NO_SCRIPT = {"python": "c", "node": "cep", "shell": "n", "command": "vV"}
# The options of `git` before its subcommand that take a separate value.
_GIT_VALUES = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"})


class _Reader:
    """Read shell text into commands, each a list of words. The words have no quotes.

    A redirect with its target, a comment, and the text of a here-document are not words. A command inside `$(...)`,
    backticks, or parentheses is a command of its own, before the command that uses it.
    """

    def __init__(self, text: str) -> None:
        self.text: str = text
        self.at: int = 0
        self.found: list[list[str]] = []
        self.open_quote: bool = False

    def _take(self, pattern: re.Pattern[str]) -> re.Match[str] | None:
        if match := pattern.match(self.text, self.at):
            self.at = match.end()
        return match

    def read(self, close: str = "", depth: int = 0) -> None:
        """Read commands up to `close`, or to the end of the text."""
        words: list[str] = []
        redirect = ""  # The redirect that takes the next word.
        documents: list[tuple[str, list[str]]] = []  # The end word and the command of each here-document on this line.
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
                self.found.append(words)
                if match[0] == "\n":
                    self._skip(documents, depth)
                    documents = []
                elif match[0] == "(" and depth < _DEPTH:
                    self.read(")", depth + 1)
                words, redirect = [], ""
            else:
                word = self._word(close, depth)
                self.at = max(self.at, start + 1)
                if redirect in ("<<", "<<-"):
                    documents.append((word, words))
                elif not redirect:
                    words.append(word)
                redirect = ""
        self.found.append(words)

    def _find(self, mark: str) -> int:
        found = self.text.find(mark, self.at)
        return len(self.text) if found < 0 else found

    def _skip(self, documents: list[tuple[str, list[str]]], depth: int) -> None:
        """Move past the here-documents that start on this line. A here-document of a shell with no script is a script, so read it."""
        for end, words in documents:
            match = re.compile(rf"^\t*{re.escape(end)}$", re.MULTILINE).search(self.text, self.at)
            body = self.text[self.at:match.start() if match else len(self.text)]
            self.at = min(match.end() + 1, len(self.text)) if match else len(self.text)
            wrapped = _readings(words, depth)[-1:]
            if wrapped and basename(wrapped[0][0]) in _SHELLS and depth < _DEPTH:
                inner = _Reader(body)
                inner.read(depth=depth + 1)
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
                parts.append(match[1])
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


def _operands(words: list[str], valued: frozenset[str]) -> tuple[list[str], list[str]]:
    """Return the leading options, and the words after them. An option in `valued` takes the next word with it."""
    options: list[str] = []
    at = 0
    while at < len(words) and len(words[at]) > 1 and words[at].startswith("-"):
        option = words[at]
        at += 1
        if option == "--":
            break
        options.append(option)
        # The last letter of a group such as `-euo` can take the value.
        at += option in valued or (option[1] != "-" and f"-{option[-1]}" in valued)
    return options, words[at:]


def _readings(words: list[str], depth: int) -> list[list[str]]:
    """Return the command as written, then the command that it wraps. A shell with `-c TEXT` gives only the commands of TEXT."""
    while words and (words[0] in _KEYWORDS or _ASSIGNMENT.match(words[0])):
        words = words[1:]
    if not words:
        return []
    name, rest = basename(words[0]), words[1:]
    if name == "eval" and depth < _DEPTH:
        return commands(" ".join(rest), depth + 1)
    if name == "uv" and (after := _operands(rest, _WRAPPERS["uv run"])[1])[:1] == ["run"]:
        name, rest = "uv run", after[1:]
    name = "shell" if name in _SHELLS else "python" if _PYTHON.fullmatch(name) else name
    if name not in _WRAPPERS or depth >= _DEPTH:
        return [words]
    options, rest = _operands(rest, _WRAPPERS[name])
    letters = "".join(option[1:] for option in options if not option.startswith("--"))
    if name == "shell" and "c" in letters and rest:
        return commands(rest[0], depth + 1)
    if set(letters) & set(_NO_SCRIPT.get(name, "")) or "--check" in options:
        return [words]
    return [words, *_readings(rest[1:] if name == "timeout" else rest, depth + 1)]


def commands(text: str, depth: int = 0) -> list[list[str]]:
    """Return the words of each command, in order. A wrapped command comes after its wrapper.

    `sudo git push` gives itself and `git push`. `python3 x.py` gives itself and `x.py`. `bash -c TEXT` gives the commands of TEXT.
    """
    reader = _Reader(text)
    reader.read(depth=depth)
    found = reader.found
    if reader.open_quote:  # The quotes do not pair, so read plain words. Then a command after the open quote still counts.
        found = [part.split() for part in re.split(r"[;&|()\n]+", text)]
    return [reading for words in found for reading in _readings(words, depth)]


def script(line: str) -> str:
    """Return TEXT of a line that is only `bash -lc TEXT`, which is how Codex logs a command. Return any other line as it is."""
    try:
        words = shlex.split(line)
    except ValueError:
        return line
    return words[2] if len(words) == 3 and basename(words[0]) in _SHELLS and words[1] in ("-c", "-lc") else line


def _letters(word: str) -> str:
    """Return the short options in a word. A longer word, such as `-maxdepth` or `-mtext`, gives only its first letter."""
    match = re.match(r"-([A-Za-z0-9]+)", word)
    return "" if match is None else match[1] if len(word) <= _GROUP and match[0] == word else match[1][0]


def _has_option(option: str, arguments: list[str]) -> bool:
    if option in arguments or any(word.split("=", 1)[0] == option for word in arguments):
        return True
    # Two dashes, or a long name such as `-delete`, must match in full.
    return not option.startswith("--") and len(option) <= _LONG and set(option[1:]) <= set("".join(map(_letters, arguments)))


def _same(word: str, pattern: str) -> bool:
    """Match one plain word. `./.env` and `.env` are the same path."""
    return fnmatchcase(word, pattern) or (word != "" and fnmatchcase(normpath(word), normpath(pattern)))

def runs(command: list[str], pattern: str) -> bool:
    """Match a command with words such as `git push --force`. Each plain word can be a glob.

    An option can sit anywhere, and `-rf` also matches `-r -f`. The plain words must follow the program in order. Between them
    only an option with the word after it or `NAME=value` can sit, so `git -C dir push` matches `git push` and `git stash push`
    does not. A word with `/` or `.` is a path and can sit at any later place, so `git add a.txt .env` matches `git add .env`.
    """
    program, *words = pattern.split()
    name, arguments = basename(command[0]), command[1:]
    # A program with a path matches the end of the path that ran.
    ran = (fnmatchcase(f"/{normpath(command[0])}", f"*/{normpath(program).lstrip('/')}") if "/" in program
           else fnmatchcase(name, program))
    if not ran or not all(_has_option(word, arguments) for word in words if word.startswith("-")):
        return False
    plain = [word for word in words if not word.startswith("-")]
    matched, value = 0, False  # `value` tells whether the next word can be the value of an option.
    for word in arguments:
        if matched == len(plain):
            break
        if word.startswith("-"):
            value = "=" not in word and (name != "git" or matched > 0 or word in _GIT_VALUES)
        elif _same(word, plain[matched]):
            matched, value = matched + 1, False
        elif value or _ASSIGNMENT.match(word) or _PATH.search(plain[matched]):
            value = False
        else:
            return False
    return matched == len(plain)
