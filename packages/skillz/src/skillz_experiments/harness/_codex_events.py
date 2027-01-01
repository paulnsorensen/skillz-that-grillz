"""Decode line-delimited Codex execution events."""
from __future__ import annotations

import re
from typing import cast

from skillz_experiments._cases import loads_untrusted, mapping


def parse_events(stdout: str) -> list[dict[str, object]]:
    """Read one JSON object per line without splitting raw Unicode separators."""
    events: list[dict[str, object]] = []
    for line in re.split(r"[\r\n]", stdout):
        if not line.strip():
            continue
        try:
            events.append(mapping(loads_untrusted(line)))
        except ValueError:
            raise RuntimeError("invalid Codex JSON event stream") from None
    return events


def error_messages(events: list[dict[str, object]]) -> list[str]:
    messages: list[str] = []
    for event in events:
        if event.get("type") not in {"error", "turn.failed"}:
            continue
        error = event.get("error")
        message = mapping(cast(object, error)).get("message") if isinstance(error, dict) else event.get("message")
        if isinstance(message, str):
            messages.append(message)
    return messages


def last_turn_failed(events: list[dict[str, object]]) -> str | None:
    """Return the message of the last `turn.failed` event, or None when there is none."""
    for event in reversed(events):
        if event.get("type") != "turn.failed":
            continue
        error = event.get("error")
        message = mapping(cast(object, error)).get("message") if isinstance(error, dict) else event.get("message")
        if isinstance(message, str):
            return message
    return None
