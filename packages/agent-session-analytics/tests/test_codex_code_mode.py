"""CLI regression for static tool sites inside a Codex code-mode exec."""

from __future__ import annotations

import pytest

from .conftest import Sandbox, needs_duckdb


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
    result = sandbox.run("ingest", "--force")
    assert result.returncode == 0, result.stderr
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
