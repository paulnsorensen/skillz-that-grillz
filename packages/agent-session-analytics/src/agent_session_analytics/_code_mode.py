"""Static direct tool sites in Codex code-mode text."""

from __future__ import annotations

import re
from collections.abc import Iterator

# Skip literals, comments, and spaced qualifiers. A spread token is not a qualifier.
_SITE = re.compile(
    r"""(?P<skip>
        //[^\n]*|/\*[\s\S]*?\*/|(?<!\.\.)\.\s+tools\s*\.
        | '(?:\\(?:\r\n|[\s\S])|[^'\\\r\n])*'
        | "(?:\\(?:\r\n|[\s\S])|[^"\\\r\n])*"
        | `(?:\\[\s\S]|[^`\\])*`
    )|(?:(?<=\.\.\.)|(?<![\w.$]))tools\s*\.\s*(?P<name>[A-Za-z_$][\w$]*)\s*\(""",
    re.VERBOSE,
)


def static_tool_names(code: str) -> Iterator[str]:
    for match in _SITE.finditer(code):
        name = match.group("name")
        if name is not None:
            yield name


def static_tool_rows(parent: dict[str, object]) -> Iterator[dict[str, object]]:
    yield parent
    call_id = parent.get("tool_use_id")
    command = parent.get("bash_cmd")
    if parent.get("harness") != "codex" or parent.get("tool_name") != "exec":
        return
    if not isinstance(call_id, str) or not call_id or not isinstance(command, str):
        return
    for ordinal, name in enumerate(static_tool_names(command), 1):
        yield {
            "harness": parent.get("harness"),
            "tool_name": name,
            "tool_use_id": f"{call_id}:{ordinal}",
            "parent_tool_use_id": call_id,
            **{key: parent.get(key) for key in ("timestamp", "sessionId", "cwd", "gitBranch")},
        }
