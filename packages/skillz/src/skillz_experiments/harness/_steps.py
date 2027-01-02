"""Turn the raw events of a journey task into harness-neutral steps for the judge.

A step is a message, `{"turn", "text"}`, or a tool call, `{"turn", "tool", "input", "output", "error"}`.
A Codex command also has `exit_code`. `turn` counts the agent turns from 1, so a step lines up with the transcript.
A step of a Codex sub-agent has `agent`, the path of that agent, and the turn of the journey that it ran in.
A Claude Agent or Task call can have host evidence: task_started, task_status, and the status of a structured tool result.
A step whose order against the other steps the events do not prove has `order`, `"overlap"` or `"unknown"`.
The evaluator bounds and redacts the steps before the judge sees them.
"""
from __future__ import annotations

import sys
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable
from typing import cast

from skillz_experiments._cases import mapping
from skillz_experiments.harness._claude._pairs import blocks

Step = dict[str, object]
Position = tuple[int, int]
Renderer = Callable[[list[dict[str, object]]], list[Step]]
# Codex items that the steps leave out: the user message is in the transcript, and reasoning is not task evidence.
_SKIPPED_ITEMS = frozenset({"userMessage", "reasoning"})


def _text(content: object) -> str | None:
    """Keep empty acknowledgements distinct from malformed tool results."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    lines: list[str] = []
    for block in cast(list[object], content):
        match block:
            case {"type": "text", "text": str(text)}:
                lines.append(text)
            case {"type": "image"}:
                continue
            case _:
                return None
    return "\n".join(lines)


def _mark_order(steps: list[Step], spans: list[tuple[Position, Position | None]]) -> None:
    """Mark each step whose span in the raw stream meets the span of another step as `order: overlap`.

    A call with no end stays open to the end of the stream, so every later step meets it. A fully ordered step gets no key.
    No span ends before it starts, so one pass in start order finds every step that meets another step.
    """
    ends = [(sys.maxsize, 0) if end is None else end for _, end in spans]
    by_start = sorted(range(len(steps)), key=lambda index: spans[index][0])
    # The extra start is later than every end, so the last step has no next step to meet.
    starts = [*(spans[index][0] for index in by_start), (sys.maxsize, 1)]
    reach: Position = (-1, 0)  # The latest end of the steps that start earlier.
    for place, index in enumerate(by_start):
        if starts[place] <= reach or starts[place + 1] <= ends[index]:
            steps[index]["order"] = "overlap"
        reach = max(reach, ends[index])


def _task_events(events: list[Step], agents: dict[str, int], steps: list[Step],
                 spans: list[tuple[Position, Position | None]]) -> None:
    """Join host lifecycle events to unique Agent requests. Never parse descriptions, summaries or message text."""
    starts: dict[str, tuple[int, Step] | None] = {}
    uses: Counter[str] = Counter()
    ends: dict[str, list[tuple[int, Step]]] = {}
    for position, event in enumerate(events):
        task = event.get("task_id")
        if event.get("type") != "system" or not isinstance(task, str) or not task.strip():
            continue
        if event.get("subtype") == "task_started":
            starts[task] = (position, event) if task not in starts else None
            if isinstance(use := event.get("tool_use_id"), str):
                uses[use] += 1
        elif event.get("subtype") in ("task_notification", "task_updated"):
            ends.setdefault(task, []).append((position, event))

    for task, start in starts.items():
        if not start:
            continue
        position, event = start
        use = event.get("tool_use_id")
        if (not isinstance(use, str) or use not in agents or uses[use] != 1
                or event.get("task_type") not in (None, "local_agent", "remote_agent")):
            continue
        index = agents[use]
        request, result = spans[index]
        if position <= request[0]:
            continue
        steps[index]["task_started"] = True
        terminals: dict[str, int] = {}
        for at, end in ends.get(task, []):
            if at <= position or end.get("tool_use_id") not in (None, use):
                continue
            match end:
                case {"subtype": "task_updated", "patch": {"status": str(value)}}:
                    status = "stopped" if value == "killed" else value
                case {"subtype": "task_notification", "status": str(value)}:
                    status = value
                case _:
                    continue
            if status in ("completed", "failed", "stopped", "killed"):
                # A second report of the same end must not extend the task.
                _ = terminals.setdefault(status, at)
        last = position
        if len(terminals) == 1:
            steps[index]["task_status"], last = terminals.popitem()
            # Child activity can outlast the call. Keep it separate from the spans used by order checks.
            # Earlier open calls already overlap this last step in _mark_order.
            parent = bisect_left(spans, (last, 0), key=lambda span: span[0]) - 1
            closed = spans[parent][1]
            if parent > index and (closed is None or closed[0] > last):
                steps[parent]["_task_overlap"] = True
        if result is not None and index + 1 < len(spans) and spans[index + 1][0][0] < last:
            steps[index]["_task_overlap"] = True


def claude_steps(events: list[dict[str, object]]) -> list[Step]:
    """Return the assistant messages and tool calls of a Claude stream. Each `result` event ends a turn.

    List completed calls at their results. Keep the launch turn and mark calls that span a turn boundary or another step.
    A call with no result, or with an ambiguous one, stays open to the end of the stream.
    """
    steps: list[Step] = []
    spans: list[tuple[Position, Position | None]] = []
    calls: dict[str, int] = {}
    # Defer completion: a second call or result for the same ID makes the pair ambiguous.
    results: dict[str, dict[str, object] | None] = {}
    answered_at: dict[str, Position] = {}
    turn = 1
    for position, event in enumerate(events):
        actor = event.get("type")
        if actor == "result":
            turn += 1
            continue
        message = mapping(event.get("message")) if isinstance(event.get("message"), dict) else {}
        role = actor if message.get("role", actor) == actor else None
        for offset, block in enumerate(blocks(message.get("content"))):
            here = (position, offset)
            kind, identifier = block.get("type"), block.get("id")
            if kind == "text" and actor == "assistant" and isinstance(block.get("text"), str):
                steps.append({"turn": turn, "text": block["text"]})
                spans.append((here, here))
            elif kind == "tool_use":
                step: Step = {"turn": turn, "tool": block.get("name"), "input": block.get("input"),
                              "output": None, "error": None}
                if role == "assistant":
                    steps.append(step)
                    spans.append((here, None))
                # Calls without usable IDs remain visible but can never take a result.
                if not isinstance(identifier, str) or not identifier.strip():
                    continue
                if role != "assistant" or identifier in calls:
                    results[identifier] = None
                else:
                    calls[identifier] = len(steps) - 1
            elif kind == "tool_result" and isinstance(answered := block.get("tool_use_id"), str):
                unique = role == "user" and answered in calls and answered not in results
                if unique and steps[calls[answered]]["turn"] != turn:
                    steps[calls[answered]]["order"] = "overlap"
                results[answered] = block if unique else None
                _ = answered_at.setdefault(answered, here)
    agents = {key: index for key, index in calls.items()
              if steps[index]["tool"] in ("Agent", "Task") and (key not in results or results[key] is not None)}
    for identifier, index in calls.items():
        result = results.get(identifier)
        if result is None:
            continue
        # The result closes the call at its position, even when its content cannot be shown as output.
        spans[index] = (spans[index][0], answered_at[identifier])
        error = result.get("is_error", False)
        output = _text(result.get("content"))
        if isinstance(error, bool) and output is not None:
            steps[index].update(output=output, error=error)
            if identifier in agents and not error:
                match events[answered_at[identifier][0]]:
                    case {"tool_use_result": {"agentId": str(child), "status": str(status)},
                          "message": {"content": [{"type": "tool_result"}]}}:
                        if child.strip() and status in ("completed", "async_launched"):
                            steps[index]["tool_result_status"] = status
                    case _:
                        pass
    if agents:
        _task_events(events, agents, steps, spans)
    _mark_order(steps, spans)
    by_completion = sorted(range(len(steps)), key=lambda index: spans[index][1] or (sys.maxsize, 0))
    return [steps[index] for index in by_completion]


def _codex_item(item: dict[str, object]) -> Step | None:
    kind = item.get("type")
    if kind == "agentMessage":
        return {"text": item.get("text")}
    if kind == "commandExecution":
        code = item.get("exitCode")
        # A command that Codex declined or could not start has no exit code.
        failed = code != 0 if isinstance(code, int) else True if item.get("status") in ("declined", "failed") else None
        return {"tool": "shell", "input": {"command": item.get("command")}, "output": item.get("aggregatedOutput"),
                "error": failed, "exit_code": code}
    if kind == "fileChange":
        return {"tool": "file_change", "input": {"changes": item.get("changes")}, "output": None,
                "error": item.get("status") not in (None, "completed")}
    if kind == "mcpToolCall":
        return {"tool": f"mcp:{item.get('server')}/{item.get('tool')}", "input": item.get("arguments"),
                "output": item.get("result"), "error": item.get("error") is not None}
    if not isinstance(kind, str) or kind in _SKIPPED_ITEMS:
        return None
    rest = {key: value for key, value in item.items() if key not in ("id", "type")}
    if kind in ("collabAgentToolCall", "subAgentActivity"):
        # Keep host status ahead of a prompt that can exceed the field limit.
        rest = {key: rest[key] for key in ("tool", "status", "kind") if key in rest} | rest
    if kind == "collabAgentToolCall":
        status = item.get("status")
        failed = False if status == "completed" else True if status in ("failed", "declined") else None
        return {"tool": kind, "input": rest, "output": None, "error": failed}
    return {"tool": kind, "input": rest, "output": None, "error": item.get("status") not in (None, "completed")}


def codex_steps(events: list[dict[str, object]]) -> list[Step]:
    """Return the completed items of a Codex app-server stream. The turns follow the order of their first event.

    A missing or duplicate start, or a call still open at completion in the same turn, leaves order unknown.
    A step whose started-to-completed span meets another step has `order: overlap`.
    """
    steps: list[Step] = []
    spans: list[tuple[Position, Position | None]] = []
    started: dict[tuple[str, str], int | None] = {}
    completed: list[tuple[str, int, bool]] = []
    turns: dict[str, int] = {}
    for position, event in enumerate(events):
        params = mapping(event.get("params")) if isinstance(event.get("params"), dict) else {}
        turn, method = params.get("turnId"), event.get("method")
        item = cast(dict[str, object], params.get("item")) if isinstance(params.get("item"), dict) else None
        if not isinstance(turn, str) or method not in ("item/started", "item/completed"):
            continue
        identifier = item.get("id") if item is not None else None
        key = (turn, identifier) if isinstance(identifier, str) and identifier else None
        if method == "item/started":
            if key is not None:
                started[key] = position if key not in started else None
            continue
        opened = started.pop(key, None) if key is not None else None
        step = _codex_item(item) if item is not None else None
        if step is not None:
            # The journey marks each event of a sub-agent, whose own turn is not a turn of the journey.
            agent = {"agent": event["agent"]} if "agent" in event else {}
            steps.append({"turn": event["journey_turn"] if agent else turns.setdefault(turn, len(turns) + 1), **agent, **step})
            spans.append(((position if opened is None else opened, 0), (position, 0)))
            completed.append((turn, position, opened is None))
        elif "agent" not in event:
            _ = turns.setdefault(turn, len(turns) + 1)
    _mark_order(steps, spans)
    # Insertion order gives the first unfinished item in each raw turn, including sub-agent turns.
    unfinished: dict[str, int] = {}
    for (turn, _), opened in started.items():
        _ = unfinished.setdefault(turn, opened or 0)
    for step, (turn, position, missing) in zip(steps, completed, strict=True):
        if missing or position >= unfinished.get(turn, sys.maxsize):
            step["order"] = "unknown"
    return steps


def journey_steps(dialect: str | None) -> Renderer | None:
    """Return the step renderer of a declared event dialect, or None for a dialect with no known shape."""
    return {"claude": claude_steps, "codex": codex_steps}.get(dialect) if dialect is not None else None
