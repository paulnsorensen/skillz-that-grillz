"""Follow the sub-agent threads that Codex starts under the root thread of a journey.

Codex sends the notifications of every thread on one stream. It names a sub-agent in an item of the parent thread: a
`subAgentActivity` item (v2 models) or a completed `spawnAgent` call (v1 models). A notification of the new thread can
arrive before that item, so the tree holds it until the parent names the thread. A thread that no parent names is an error.

A sub-agent can outlive the turn of its parent, and a message to an idle sub-agent can start its turn after the parent
turn ends. The journey turn is over when no thread of the tree runs or is about to run.
"""
from __future__ import annotations

from typing import cast, final

from skillz_experiments._cases import mapping, string

Event = dict[str, object]
Tokens = dict[str, int]
_FIELDS = (("input_tokens", "inputTokens"), ("cached_input_tokens", "cachedInputTokens"), ("output_tokens", "outputTokens"))


def _tokens(snapshot: dict[str, object]) -> Tokens:
    counts: Tokens = {}
    for name, source in _FIELDS:
        count = snapshot.get(source)
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise RuntimeError(f"Codex app-server sent invalid token usage: {source}")
        counts[name] = count
    return counts


def _foreign(root: str, event: Event) -> RuntimeError:
    thread = mapping(event.get("params")).get("threadId")
    return RuntimeError("Codex app-server changed the journey thread: "
                        + f"method={event.get('method')!r}, threadId={thread!r}, expected={root!r}")


@final
class AgentTree:
    """The root thread of one journey and its sub-agents. Without `enabled`, any other thread is an error."""

    def __init__(self, root: str, *, enabled: bool) -> None:
        self.root = root
        self.enabled = enabled
        self.names: dict[str, str] = {}  # Each sub-agent thread and its agent path.
        self.root_turns: list[str] = []
        self.notified: set[str] = set()  # Sub-agents with a new message. It can start a turn, or wait for a later one.
        self._starting: set[str] = set()
        self._running: set[str] = set()
        self._held: dict[str, list[Event]] = {}
        self._turns: dict[str, int] = {}  # The journey turn of each sub-agent turn.
        self._totals: dict[str, Tokens] = {}
        self._charged: dict[str, Tokens] = {}
        self._unmetered: set[str] = set()  # Threads whose current turn has no token count yet.

    @property
    def busy(self) -> bool:
        return bool(self._starting or self._running)

    def begin(self, turn: str) -> None:
        """Start a journey turn with the root turn `turn`."""
        self.root_turns.append(turn)
        self._unmetered.add(self.root)

    def owns(self, event: Event) -> bool:
        """Record one thread notification. Return whether the caller handles it as an event of the root thread."""
        params, method = mapping(event.get("params")), event.get("method")
        if method == "thread/started":
            started = mapping(params.get("thread"))
            if (thread := started.get("id")) != self.root:
                if not self.enabled or not isinstance(thread, str) or not self._known(started.get("parentThreadId")):
                    raise RuntimeError("Codex app-server started another journey thread")
                self._announce(thread, None)
            return False
        thread = params.get("threadId")
        if thread == self.root:
            self._read_item(params, method)
            self._meter(self.root, event)
            return True
        if not self.enabled or not isinstance(thread, str):
            raise _foreign(self.root, event)
        if thread in self.names:
            self._follow(thread, event)
        else:
            self._held.setdefault(thread, []).append(event)
        return False

    def finish(self) -> Tokens | None:
        """End a journey turn. Return the tokens of the whole tree, or None when a thread reported no count.

        A turn without a count charges nothing, so the next complete count covers it.
        """
        for events in self._held.values():
            raise _foreign(self.root, events[0])
        if self._unmetered:
            return None
        spent = {name: sum(total[name] - self._charged[thread][name] for thread, total in self._totals.items())
                 for name, _ in _FIELDS}
        self._charged = dict(self._totals)
        return spent

    def _known(self, thread: object) -> bool:
        return thread == self.root or thread in self.names

    def _announce(self, thread: str, path: object) -> None:
        if self._known(thread):
            return
        self.names[thread] = path if isinstance(path, str) and path else f"agent-{len(self.names) + 1}"
        self._starting.add(thread)
        for event in self._held.pop(thread, []):
            self._follow(thread, event)

    def _follow(self, thread: str, event: Event) -> None:
        """Record a notification of a sub-agent, and mark it with the agent and the journey turn for the trace readers."""
        method, params = event.get("method"), mapping(event.get("params"))
        turn = params.get("turnId")
        if method in ("turn/started", "turn/completed"):
            state = mapping(params.get("turn"))
            turn = state.get("id")
            self._starting.discard(thread)
            if method == "turn/started":
                self._turns[str(turn)] = len(self.root_turns)
                self.notified.discard(thread)
                self._running.add(thread)
                self._unmetered.add(thread)
            else:
                self._running.discard(thread)
                if state.get("status") != "completed":  # A failed or stopped turn may never report a count.
                    self._unmetered.discard(thread)
        elif method == "thread/closed" or (method == "thread/status/changed"
                                           and mapping(params.get("status")).get("type") == "systemError"):
            self._starting.discard(thread)
        event["agent"] = self.names[thread]
        event["journey_turn"] = self._turns.get(str(turn), len(self.root_turns))
        self._read_item(params, method)
        self._meter(thread, event)

    def _read_item(self, params: dict[str, object], method: object) -> None:
        """Learn from an item of a known thread which sub-agents it starts, messages, or stops."""
        if not self.enabled or method not in ("item/started", "item/completed"):
            return
        item = mapping(params.get("item"))
        if item.get("type") == "subAgentActivity":
            thread, kind = string(item.get("agentThreadId"), "Codex sub-agent thread id"), item.get("kind")
            self._announce(thread, item.get("agentPath"))
            if kind == "interacted" and method == "item/started":
                self.notified.add(thread)
            elif kind == "interrupted":
                self._starting.discard(thread)
        elif item.get("type") == "collabAgentToolCall":
            receivers = item.get("receiverThreadIds")
            for receiver in cast(list[object], receivers) if isinstance(receivers, list) else []:
                thread = string(receiver, "Codex sub-agent thread id")
                if item.get("tool") == "spawnAgent":
                    self._announce(thread, None)
                elif item.get("tool") in ("sendInput", "followupTask") and method == "item/started":
                    self.notified.add(thread)

    def _meter(self, thread: str, event: Event) -> None:
        if event.get("method") != "thread/tokenUsage/updated":
            return
        usage = mapping(mapping(event.get("params")).get("tokenUsage"))
        total = _tokens(mapping(usage.get("total")))
        if thread not in self._totals:
            # The count of a sub-agent could include a forked parent history: charge its own requests only.
            own = total if thread == self.root else _tokens(mapping(usage.get("last")))
            self._totals[thread] = self._charged[thread] = {name: max(0, total[name] - own[name]) for name in total}
        for name, source in _FIELDS:
            if total[name] < self._totals[thread][name]:
                raise RuntimeError(f"Codex app-server token usage decreased: {source}")
        self._totals[thread] = total
        self._unmetered.discard(thread)
