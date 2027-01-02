"""Read the top-level fields of a SKILL.md or agent frontmatter block, with the standard library only.

Wedge bundles only pure-Python wheels, so a YAML parser cannot ship in the `.pyz` assets. This reader
handles the flat `key: value` shape that these files use and rejects what it cannot read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_BYTES = 262144
BLOCK_SCALAR = re.compile(r"[|>](?:[+-]?\d?|\d[+-])")
COMMENT = re.compile(r"(?:^|\s)#.*$")
# A supported top-level line: a plain identifier key, or a quoted key without escapes, then `:` and a space or the end.
TOP_KEY = re.compile(r"""^(?:"([^"\\]*)"|'([^']*)'|([A-Za-z_][A-Za-z0-9_-]*))[ \t]*:(?:[ \t]+(.*))?$""")
QUOTED = re.compile(r"^([\"'])(.*?)\1\s*(?:#.*)?$", re.S)
BLOCK_HEADERS = frozenset({">", ">-", "|", "|-"})
# The YAML 1.2 core schema spellings of the boolean true. A quoted `"true"` is a string.
TRUE = frozenset({"true", "True", "TRUE"})
FLOW_INTERNAL = re.compile(r"[{,]\s*internal:\s*[\"']?true[\"']?\s*[,}]")
INTERNAL = re.compile(r"^internal:\s*[\"']?true[\"']?\s*(?:#.*)?$")


def read_lines(path: Path) -> list[str]:
    """Read a UTF-8 text file of at most MAX_BYTES. Raise `ValueError` that names the file."""
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError(f"{path} must be a regular file of at most {MAX_BYTES} bytes")
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        raise ValueError(f"{path} must be UTF-8 text") from None


@dataclass
class Field:
    """One top-level frontmatter field: its 1-based line, its raw value text, and its continuation lines."""

    line: int
    value: str
    block: list[tuple[int, str]] = field(default_factory=lambda: [])

    def text(self) -> str:
        if self.value in BLOCK_HEADERS:
            return self._block_scalar()
        if self.value[:1] in (">", "|"):
            return ("\n" if self.value[0] == "|" else " ").join(text for _, text in self.block)
        parts = [self.value, *(text for _, text in self.block if self.value[:1] in ("'", '"') or not text.startswith("#"))]
        if self.value[:1] in ("'", '"'):
            joined = " ".join(parts)
            quoted = QUOTED.match(joined)
            return quoted[2] if quoted else joined
        return " ".join(part for part in (COMMENT.sub("", part).strip() for part in parts) if part)

    def is_true(self) -> bool:
        """Return whether the value is the plain boolean `true`. A quoted value or a block scalar is a string, so it is not.

        A plain value reads with its continuation lines, and a continuation line that holds only a comment adds nothing.
        """
        return self.value[:1] not in ("'", '"', ">", "|") and self.text() in TRUE

    def _block_scalar(self) -> str:
        rows = [text for _, text in self.block]
        while rows and not rows[-1].strip():
            _ = rows.pop()
        indent = min((len(row) - len(row.lstrip()) for row in rows if row.strip()), default=0)
        rows = [row[indent:] for row in rows]
        if self.value[0] == "|":
            body = "\n".join(rows)
        else:
            body = ""
            pending = 0
            for row in rows:
                if not row.strip():
                    pending += 1
                    continue
                body += ("\n" * pending if pending else " " if body else "") + row
                pending = 0
        return body if self.value.endswith("-") or not body else body + "\n"


def read_fields(lines: list[str], end: int) -> tuple[dict[str, Field], list[int]]:
    """Read the top-level fields of `lines[1:end]`, and fail closed on each line that no supported form reads.

    A supported field line is `key: value` or `key:`, with a plain identifier key or a quoted key without escapes.
    Indented lines, and `- ` items below a value that holds only a comment or nothing, continue the field above them. Blank lines and `#` comments
    are skipped. Return the fields and the 1-based numbers of the other lines. Such a line ends the field above it,
    and its indented children join no field.
    """
    fields: dict[str, Field] = {}
    unreadable: list[int] = []
    current: Field | None = None
    for number, line in enumerate(lines[1:end], 2):
        match = TOP_KEY.match(line)
        if match:
            current = Field(number, (match[4] or "").strip())
            fields[next(key for key in match.groups()[:3] if key is not None)] = current
        elif current is not None and current.value in BLOCK_HEADERS and (not line.strip() or line[0] in " \t"):
            current.block.append((number, line.rstrip()))
        elif current is not None and line.strip() and (line[0] in " \t" or _empty(current.value) and line.startswith("- ")):
            current.block.append((number, line.strip()))
        elif line.strip() and not line.startswith("#") and not (unreadable and current is None and line[0] in " \t"):
            unreadable.append(number)
            current = None
    return fields, unreadable


def _empty(value: str) -> bool:
    """Return whether a field value holds nothing but an optional comment."""
    return not COMMENT.sub("", value).strip()


def internal_metadata(fields: dict[str, Field]) -> tuple[int, str] | None:
    """Return the line and text that set `metadata.internal: true`, or None."""
    metadata = fields.get("metadata")
    if metadata is None:
        return None
    if FLOW_INTERNAL.search(metadata.value):
        return metadata.line, metadata.value
    return next(((number, text) for number, text in metadata.block if INTERNAL.match(text)), None)


def child_line(lines: list[str], parent: str, pattern: re.Pattern[str]) -> int | None:
    """Return the 1-based line of the first direct child of the top-level `parent:` key that matches `pattern`.

    The parent key may be quoted and may hold a trailing comment, but no value.
    """
    inside = False
    indent: int | None = None
    for number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        depth = len(line) - len(line.lstrip())
        if depth == 0:
            match = TOP_KEY.match(line.rstrip())
            inside, indent = match is not None and parent in match.groups()[:3] and _empty(match[4] or ""), None
        elif inside and (indent is None or depth == indent):
            indent = depth
            if pattern.match(line.strip()):
                return number
    return None


def _unquote(text: str) -> str:
    """Strip one matching pair of quotes and a trailing comment. Raise `ValueError` for a broken quote."""
    text = text.strip()
    if text[:1] in ("'", '"'):
        quote = text[0]
        end = 1
        while end < len(text) and text[end] != quote:
            end += 2 if quote == '"' and text[end] == "\\" else 1
        rest = text[end + 1:]
        if end >= len(text) or (rest.strip() and not rest[:1].isspace() or COMMENT.sub("", rest).strip()):
            raise ValueError("frontmatter has a broken quote")
        return text[1:end]
    text = COMMENT.sub("", text).strip()
    if text[:1] in ("[", "{") and text[-1] != {"[": "]", "{": "}"}[text[0]]:
        raise ValueError("frontmatter has an open collection")
    return text


def read_frontmatter(text: str) -> dict[str, str]:
    """Return the top-level fields of the leading frontmatter block as strings.

    A value loses its quotes and trailing comment. A plain value that continues on indented lines reads as its
    lines joined by single spaces. A block scalar (`|`, `>-`, ...) reads as its body, so an
    empty body is an empty value. A nested mapping or list reads as an empty value. Raise `ValueError` when the
    text has no `---` delimiters or a top-level line is not a `key: value` pair.
    """
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("file needs frontmatter delimiters")
    block = lines[1:lines.index("---", 1)]
    fields: dict[str, str] = {}
    index = 0
    while index < len(block):
        line = block[index]
        index += 1
        if not line.strip() or line[0].isspace() or line[0] == "#" or line.startswith("- "):
            continue
        key, separator, value = line.partition(":")
        if not separator and not key.startswith("? "):
            raise ValueError("frontmatter line is not a key")
        key = _unquote(key.removeprefix("? "))
        value = COMMENT.sub("", value).strip()
        if BLOCK_SCALAR.fullmatch(value):
            body: list[str] = []
            while index < len(block) and (not block[index].strip() or block[index][0].isspace()):
                body.append(block[index].strip())
                index += 1
            fields[key] = "\n".join(body).strip()
        elif value[:1] not in ("", "'", '"', "[", "{"):
            parts = [value]
            while index < len(block) and block[index].strip() and block[index][0].isspace():
                if not block[index].lstrip().startswith("#"):
                    parts.append(COMMENT.sub("", block[index]).strip())
                index += 1
            fields[key] = " ".join(part for part in parts if part)
        else:
            fields[key] = _unquote(line.partition(":")[2]) if separator else ""
    return fields


def skill_frontmatter(target: Path) -> dict[str, str]:
    """Return nonempty top-level fields of the target's SKILL.md, or no fields when unreadable."""
    skill = target / "SKILL.md"
    try:
        fields = read_frontmatter(skill.read_text(encoding="utf-8")) if skill.is_file() else {}
    except ValueError:
        return {}
    return {key: value for key, value in fields.items() if value}
