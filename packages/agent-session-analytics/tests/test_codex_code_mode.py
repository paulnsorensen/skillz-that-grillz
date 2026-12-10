"""CLI regression for static tool sites inside a Codex code-mode exec."""

from __future__ import annotations

import json
from typing import cast

import pytest

from .conftest import Sandbox, needs_duckdb


def _write_exec(sandbox: Sandbox, code: str) -> None:
    _ = sandbox.write_log(
        "codex/sessions/2026/01/01/rollout.jsonl",
        [
            {"timestamp": "2026-01-01T00:00:00Z", "type": "session_meta", "payload": {"id": "s1", "cwd": "/w"}},
            {"timestamp": "2026-01-01T00:00:01Z", "type": "response_item", "payload": {
                "type": "custom_tool_call", "name": "exec", "input": code, "call_id": "k1",
            }},
            {"timestamp": "2026-01-01T00:00:02Z", "type": "response_item", "payload": {
                "type": "custom_tool_call_output", "output": "done", "call_id": "k1",
            }},
        ],
    )


@needs_duckdb
@pytest.mark.ac("gh-794:AC-1")
def test_codex_exec_static_tool_sites(sandbox: Sandbox) -> None:
    code = (
        "const a = await tools.mcp__alpha__search({q: 1});\n"
        "tools.exec_command({cmd: 'pwd'});\n"
        "tools . mcp__alpha__search ({q: 2});\n"
        "tools.Agent({});\n"
        "// tools.mcp__ignored__comment({});\n"
        "const s = 'tools.mcp__ignored__string({})';\n"
        "other.tools.mcp__ignored__qualified({});\n"
        "other. tools.mcp__ignored__spaced({});\n"
    )
    _write_exec(sandbox, code)
    result = sandbox.run("ingest", "--force")
    assert result.returncode == 0, result.stderr
    summary = cast(dict[str, object], json.loads(result.stdout))
    assert summary["coverage"] == [
        {
            "harness": "codex",
            "tool_uses": 1,
            "results_joined_pct": 100.0,
            "tool_results": 1,
            "explicit_error_flag_pct": 100.0,
        },
    ]
    counts = cast(dict[str, object], summary["counts"])
    assert counts["tool_uses"] == 5
    assert sandbox.query("SELECT tool_name FROM mcp_calls ORDER BY tool_use_id") == [
        {"tool_name": "mcp__alpha__search"}, {"tool_name": "mcp__alpha__search"},
    ]
    assert sandbox.query(
        "SELECT tool_name, tool_use_id, parent_tool_use_id, bash_cmd FROM tool_uses ORDER BY tool_use_id"
    ) == [
        {"tool_name": "exec", "tool_use_id": "k1", "parent_tool_use_id": None, "bash_cmd": code},
        {"tool_name": "mcp__alpha__search", "tool_use_id": "k1:1", "parent_tool_use_id": "k1", "bash_cmd": None},
        {"tool_name": "exec_command", "tool_use_id": "k1:2", "parent_tool_use_id": "k1", "bash_cmd": None},
        {"tool_name": "mcp__alpha__search", "tool_use_id": "k1:3", "parent_tool_use_id": "k1", "bash_cmd": None},
        {"tool_name": "Agent", "tool_use_id": "k1:4", "parent_tool_use_id": "k1", "bash_cmd": None},
    ]
    assert sandbox.query("SELECT tool_use_id, content FROM tool_results") == [
        {"tool_use_id": "k1", "content": "done"}
    ]
    assert sandbox.query("SELECT * FROM agent_spawns") == []


@needs_duckdb
@pytest.mark.ac("gh-794:AC-1")
@pytest.mark.parametrize(
    "code",
    [
        pytest.param(
            "const s = 'continued\\\ntools.mcp__fake__quoted({})';\n"
            + "await tools.mcp__real__search({});\nconst end = 'ok';",
            id="continued-single",
        ),
        pytest.param(
            'const s = "continued\\\r\ntools.mcp__fake__quoted({})";\n'
            + 'await tools.mcp__real__search({});\nconst end = "ok";',
            id="continued-double",
        ),
        pytest.param("const re = /'/;\nawait tools.mcp__real__search({q: 'x'});", id="regex-quote"),
        pytest.param("const xs = [...tools.mcp__real__search({})];", id="spread"),
        pytest.param("const xs = [... tools.mcp__real__search({})];", id="spaced-spread"),
        pytest.param(
            "const pattern = /tools.mcp__fake(foo)[/][']/gi; " +
            "const value = 18 / tools.mcp__real__search({}) / 3;",
            id="regex-and-division",
        ),
        pytest.param("const re = /'/; tools.mcp__real__search({});", id="regex-quote-same-line"),
        pytest.param(
            "tools /* tools.fake() */ . // tools.fake()\n mcp__real__search /* ) */ ({});",
            id="comment-between-tokens",
        ),
        pytest.param(
            "other. /* keep qualified */ tools.mcp__fake__qualified({}); " +
            "[... /* source */ tools /* note */ .mcp__real__search()];",
            id="qualified-versus-spread",
        ),
        pytest.param(
            "fn(/tools.fake(foo)\\/bar[']/); tools.mcp__real__search({});",
            id="regex-in-argument",
        ),
    ],
)
def test_codex_exec_tool_site_boundaries(sandbox: Sandbox, code: str) -> None:
    _write_exec(sandbox, code)
    result = sandbox.run("ingest", "--force")
    assert result.returncode == 0, result.stderr
    assert sandbox.query("SELECT tool_name FROM tool_uses WHERE parent_tool_use_id = 'k1'") == [
        {"tool_name": "mcp__real__search"},
    ]


@needs_duckdb
@pytest.mark.ac("gh-794:AC-1")
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        pytest.param(
            "tools.mcp__real__first(); /* tools.mcp__fake() */ " +
            "const x = /tools.fake(x)/; tools// continue\n.mcp__real__second();",
            ["mcp__real__first", "mcp__real__second"],
            id="source-order",
        ),
        pytest.param(
            "if (ready) /tools.mcp__fake()/.test(input); " +
            "const ratio = amount / tools.mcp__real__divide({}) / 2;",
            ["mcp__real__divide"],
            id="control-regex-and-division",
        ),
    ],
)
def test_codex_exec_tool_site_order(sandbox: Sandbox, code: str, expected: list[str]) -> None:
    _write_exec(sandbox, code)
    result = sandbox.run("ingest", "--force")
    assert result.returncode == 0, result.stderr
    assert sandbox.query(
        "SELECT tool_name, tool_use_id FROM tool_uses WHERE parent_tool_use_id = 'k1' ORDER BY tool_use_id"
    ) == [
        {"tool_name": name, "tool_use_id": f"k1:{ordinal}"}
        for ordinal, name in enumerate(expected, 1)
    ]
    assert sandbox.query("SELECT tool_use_id FROM tool_results") == [{"tool_use_id": "k1"}]


@needs_duckdb
@pytest.mark.ac("gh-794:AC-1")
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        pytest.param(
            "await tools.outer(tools.inner()); tools.last();",
            ["outer", "inner", "last"],
            id="nested-source-order",
        ),
        pytest.param(
            "const t = `tools.fake() ${tools.hidden()}`; " +
            "tools?.optional(); tools['computed'](); other.tools.qualified(); tools.real();",
            ["real"],
            id="non-direct-sites",
        ),
        pytest.param("tools.valid(); const broken = ;", [], id="invalid-syntax-fails-closed"),
        pytest.param("await tools.real(); export {};", ["real"], id="top-level-await-module"),
        pytest.param("return tools.invalid();", [], id="invalid-top-level-return"),
    ],
)
def test_codex_exec_parser_boundaries(sandbox: Sandbox, code: str, expected: list[str]) -> None:
    _write_exec(sandbox, code)
    result = sandbox.run("ingest", "--force")
    assert result.returncode == 0, result.stderr
    assert sandbox.query(
        "SELECT tool_name, tool_use_id, parent_tool_use_id FROM tool_uses " +
        "WHERE parent_tool_use_id = 'k1' ORDER BY tool_use_id"
    ) == [
        {"tool_name": name, "tool_use_id": f"k1:{ordinal}", "parent_tool_use_id": "k1"}
        for ordinal, name in enumerate(expected, 1)
    ]
    assert sandbox.query("SELECT tool_use_id, content FROM tool_results") == [
        {"tool_use_id": "k1", "content": "done"}
    ]


@needs_duckdb
@pytest.mark.ac("gh-794:AC-1")
def test_codex_exec_without_call_id_keeps_wrapper_only(sandbox: Sandbox) -> None:
    code = "await tools.mcp__alpha__search({q: 1});"
    _ = sandbox.write_log(
        "codex/sessions/2026/01/01/rollout.jsonl",
        [
            {"timestamp": "2026-01-01T00:00:00Z", "type": "session_meta", "payload": {"id": "s1", "cwd": "/w"}},
            {"timestamp": "2026-01-01T00:00:01Z", "type": "response_item", "payload": {
                "type": "custom_tool_call", "name": "exec", "input": code,
            }},
            {"timestamp": "2026-01-01T00:00:02Z", "type": "response_item", "payload": {
                "type": "custom_tool_call_output", "output": "done",
            }},
        ],
    )
    result = sandbox.run("ingest", "--force")
    assert result.returncode == 0, result.stderr
    assert sandbox.query(
        "SELECT tool_name, tool_use_id, parent_tool_use_id, bash_cmd FROM tool_uses"
    ) == [{"tool_name": "exec", "tool_use_id": None, "parent_tool_use_id": None, "bash_cmd": code}]
    assert sandbox.query("SELECT * FROM mcp_calls") == []
    assert sandbox.query("SELECT tool_use_id, content FROM tool_results") == [
        {"tool_use_id": None, "content": "done"}
    ]


@needs_duckdb
@pytest.mark.ac("gh-794:AC-1")
@pytest.mark.parametrize(
    "code",
    [
        pytest.param("let i = 1; i++ / tools.real(1) / 2;", id="postfix-and-division"),
        pytest.param("if (ok) f(); else /tools.fake(foo)/.test(s); tools.real(1);", id="else-and-regex"),
        pytest.param("if (ok) {} /tools.fake(foo)/.test(s); tools.real(1);", id="block-and-regex"),
        pytest.param("obj.if() / tools.real(1) / 2;", id="keyword-method-and-division"),
        pytest.param("obj.return / tools.real(1) / 2;", id="keyword-property-and-division"),
        pytest.param("tools // note\r .real(1);", id="cr-after-line-comment"),
        pytest.param("tools // note\u2028 .real(1);", id="line-separator-after-comment"),
        pytest.param("tools // note\u2029 .real(1);", id="paragraph-separator-after-comment"),
    ],
)
def test_codex_exec_javascript_grammar(sandbox: Sandbox, code: str) -> None:
    _write_exec(sandbox, code)
    result = sandbox.run("ingest", "--force")
    assert result.returncode == 0, result.stderr
    assert sandbox.query(
        "SELECT tool_name, tool_use_id, parent_tool_use_id FROM tool_uses " +
        "WHERE parent_tool_use_id = 'k1'"
    ) == [{"tool_name": "real", "tool_use_id": "k1:1", "parent_tool_use_id": "k1"}]
    assert sandbox.query("SELECT tool_use_id, content FROM tool_results") == [
        {"tool_use_id": "k1", "content": "done"}
    ]
