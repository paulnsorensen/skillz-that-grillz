"""A malformed log field is dropped instead of stopping the ingest. No DuckDB needed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from agent_session_analytics._adapters import codex_normalize, cursor_normalize, pi_normalize


def test_pi_rows_keep_their_valid_parts(tmp_path: Path) -> None:
    path = tmp_path / "session.jsonl"
    entries = [
        {"type": "session", "id": "s1", "cwd": "/work"},
        {"type": "message", "message": {"role": "assistant", "content": 5, "stopReason": ["x"]}},
        {
            "type": "message",
            "message": {
                "role": "toolResult",
                "toolCallId": "c1",
                "content": [{"type": "text", "text": 7}, {"type": "text", "text": "ok"}],
            },
        },
    ]
    _ = path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    rows = list(pi_normalize(str(path)))
    envelope = {"harness": "pi", "timestamp": None, "sessionId": "s1", "cwd": "/work"}
    usage = {
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_input_tokens": None,
        "cache_creation_input_tokens": None,
    }
    assert rows == [
        envelope | {"type": "assistant", "message": {"content": [], "usage": usage}},
        envelope
        | {
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "c1", "content": "ok", "is_error": "false"}
                ]
            },
        },
    ]


def test_cursor_user_text_that_is_not_a_string_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "cursor"
    transcripts = root / "projects" / "sample" / "agent-transcripts"
    transcripts.mkdir(parents=True)
    path = transcripts / "t1.jsonl"
    stamp = "<timestamp>Monday, Jan 5, 2026, 10:00 AM (UTC+0)</timestamp> go"
    entries = [
        {
            "role": "user",
            "message": {"content": [{"type": "text", "text": 9}, {"type": "text", "text": stamp}]},
        },
        {"type": "turn_ended", "status": "completed"},
    ]
    _ = path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    monkeypatch.setenv("CURSOR_HOME", str(root))
    rows = list(cursor_normalize(str(path)))
    assert len(rows) == 1
    assert rows[0]["timestamp"] == "2026-01-05T10:00:00Z"


@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        ("Monday, Jan 5, 2026, 10:00 AM (UTC+0)", "2026-01-05T10:00:00Z"),
        ("Monday, Jan 5, 2026, 10:00 AM (UTC-7)", "2026-01-05T17:00:00Z"),
        ("Monday, Jan 5, 2026, 10:00 AM (UTC+5)", "2026-01-05T05:00:00Z"),
        ("Monday, Jan 5, 2026, 1:30 AM (UTC+5)", "2026-01-04T20:30:00Z"),
    ],
)
def test_cursor_timestamp_applies_the_utc_offset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stamp: str, expected: str
) -> None:
    root = tmp_path / "cursor"
    transcripts = root / "projects" / "sample" / "agent-transcripts"
    transcripts.mkdir(parents=True)
    path = transcripts / "t1.jsonl"
    text = f"<timestamp>{stamp}</timestamp> go"
    entries = [
        {"role": "user", "message": {"content": [{"type": "text", "text": text}]}},
        {"type": "turn_ended", "status": "completed"},
    ]
    _ = path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    monkeypatch.setenv("CURSOR_HOME", str(root))
    rows = list(cursor_normalize(str(path)))
    assert len(rows) == 1
    assert rows[0]["timestamp"] == expected

def test_codex_error_flag_survives_a_later_unusable_block(tmp_path: Path) -> None:
    header = "Script completed\nWall time: 0.1 seconds\nOutput:\n"
    trailers: dict[str, dict[str, object]] = {
        "non-text block": {"type": "input_image", "image_url": "data:image/png;base64,AAAA"},
        "null text": {"type": "input_text", "text": None},
    }
    for name, trailer in trailers.items():
        output = [
            {"type": "input_text", "text": header},
            {"type": "input_text", "text": json.dumps({"status": "error"})},
            trailer,
        ]
        entry = {
            "type": "response_item",
            "payload": {"type": "function_call_output", "call_id": "c1", "output": output},
        }
        path = tmp_path / f"rollout-{name.replace(' ', '-')}.jsonl"
        _ = path.write_text(json.dumps(entry) + "\n")
        rows = list(codex_normalize(str(path)))
        assert len(rows) == 1, name
        message = cast(dict[str, list[dict[str, object]]], rows[0]["message"])
        assert message["content"][0]["is_error"] == "true", name
