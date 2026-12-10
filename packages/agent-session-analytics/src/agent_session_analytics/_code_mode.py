"""Static direct tool sites in Codex code-mode text."""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from typing import Protocol, cast


class _Parser(Protocol):
    Error: type[Exception]

    def parseModule(self, code: str, config: dict[str, bool]) -> object: ...
    def toDict(self, tree: object) -> object: ...


def static_tool_names(code: str) -> Iterator[str]:
    parser = cast(_Parser, cast(object, importlib.import_module("esprima")))
    try:
        tree = parser.parseModule(code, {"range": True})
    except (parser.Error, RecursionError, ValueError):
        return

    try:
        root = parser.toDict(tree)
    except (RecursionError, ValueError):
        return
    sites: list[tuple[int, str]] = []
    stack: list[object] = [root]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            stack.extend(cast(list[object], current))
            continue
        if not isinstance(current, dict):
            continue
        node = cast(dict[str, object], current)
        if node.get("type") == "TemplateLiteral":
            continue
        if node.get("type") == "CallExpression":
            raw_callee = node.get("callee")
            if isinstance(raw_callee, dict):
                callee = cast(dict[str, object], raw_callee)
                if (callee.get("type") == "MemberExpression" and not callee.get("computed")
                        and not callee.get("optional") and not node.get("optional")):
                    raw_owner = callee.get("object")
                    raw_property = callee.get("property")
                    if isinstance(raw_owner, dict) and isinstance(raw_property, dict):
                        owner = cast(dict[str, object], raw_owner)
                        property_ = cast(dict[str, object], raw_property)
                        position = node.get("range")
                        name = property_.get("name")
                        if (owner.get("type") == "Identifier" and owner.get("name") == "tools"
                                and property_.get("type") == "Identifier" and isinstance(name, str)
                                and isinstance(position, list) and position
                                and isinstance(position[0], int)):
                            sites.append((position[0], name))
        stack.extend(node.values())
    for _, name in sorted(sites):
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
