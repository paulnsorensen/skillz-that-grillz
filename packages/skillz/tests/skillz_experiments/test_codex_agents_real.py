"""The installed Codex runs a journey with a sub-agent. A scripted model on loopback answers, so no live call happens."""
from __future__ import annotations

import json
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._budget import Budget
from skillz_experiments.evaluation import Reply, Transcript
from skillz_experiments.harness import _codex
from skillz_experiments.harness._codex_config import configuration
from skillz_experiments.harness._steps import codex_steps
from test_journey import contract, journey_case

MODEL = "gpt-6.2-sol"  # Its catalog entry sets `multi_agent_version: v2`.
ROOT, WORKER = "/root", "/root/worker"
Item = dict[str, object]


def say(text: str) -> Item:
    return {"type": "message", "role": "assistant", "id": "m", "content": [{"type": "output_text", "text": text}]}


def shell(command: str) -> Item:
    return {"type": "custom_tool_call", "namespace": "functions", "name": "exec",
            "input": f"text(await tools.exec_command({{cmd: {json.dumps(command)}}}))"}


def agents(name: str, **arguments: str) -> Item:
    return {"type": "function_call", "namespace": "collaboration", "name": name, "arguments": json.dumps(arguments)}


@dataclass
class Model:
    """Answer each request of an agent with the next item of its plan."""

    plans: dict[str, list[Item]]
    port: int = 0
    requests: list[str] = field(default_factory=list[str])
    spawn_tool: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    def answer(self, body: dict[str, object]) -> Item:
        metadata = cast(dict[str, str], body["client_metadata"])["x-codex-turn-metadata"]
        agent = cast(str, json.loads(metadata)["agent_name"])
        with self.lock:
            self.requests.append(agent)
            self.spawn_tool = self.spawn_tool or '"spawn_agent"' in json.dumps(body)
            return self.plans[agent].pop(0) | {"call_id": f"call-{len(self.requests)}"}


@pytest.fixture
def model() -> Iterator[Model]:
    script = Model({})

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802, V105 - the name that BaseHTTPRequestHandler dispatches
            body = self.rfile.read(int(self.headers["content-length"]))
            item = script.answer(cast(dict[str, object], json.loads(body)))
            usage = {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 10}, "output_tokens": 5,
                     "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 105}
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for event in ({"type": "response.created", "response": {"id": "r"}},
                          {"type": "response.output_item.done", "output_index": 0, "item": item},
                          {"type": "response.completed", "response": {"id": "r", "usage": usage}}):
                _ = self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

        def log_message(self, format: str, *args: object) -> None:  # pyright: ignore[reportImplicitOverride]
            """Keep the test output clean."""

    listener = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    script.port = listener.server_port
    threading.Thread(target=listener.serve_forever, daemon=True).start()
    try:
        yield script
    finally:
        listener.shutdown()
        listener.server_close()


@pytest.fixture
def real_codex(harness_bin: Path, host_login: Path, model: Model, monkeypatch: pytest.MonkeyPatch) -> None:
    """Select the installed Codex, and add only the loopback model provider to the settings of the runner."""
    codex_home = host_login.parents[1] / ".codex"
    codex_home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    path = os.pathsep.join(entry for entry in os.environ.get("PATH", "").split(os.pathsep)
                           if Path(entry).resolve() != harness_bin.resolve())
    if shutil.which("codex", path=path) is None:
        pytest.skip("real Codex CLI is absent outside pytest harness bin")
    if Path("/etc/codex/skills").exists():
        pytest.skip("admin skill roots stop the Codex transport")
    monkeypatch.setenv("PATH", path)
    provider = (f'model_providers.script={{name="script",base_url="http://127.0.0.1:{model.port}/v1",wire_api="responses",'
                + "request_max_retries=0,stream_max_retries=0}")
    original = cast(Callable[..., list[str]], configuration)

    def configured(*args: object, **options: object) -> list[str]:
        return [*original(*args, **options), "-c", 'model_provider="script"', "-c", provider]

    monkeypatch.setattr(_codex, "configuration", configured)


def load(skill: str) -> list[Item]:
    return [shell(f"/usr/bin/cat .agents/skills/{skill}/{name}") for name in ("SKILL.md", "EXPERIMENT_MARKER")]


@pytest.mark.ac("codex-agents:AC-7")
@pytest.mark.usefixtures("real_codex")
def test_a_real_codex_journey_keeps_a_sub_agent_in_the_sandbox_and_counts_its_work(tmp_path: Path, model: Model) -> None:
    case, candidate = journey_case(tmp_path, contract(), 2)
    sealed = tmp_path / "sealed"
    _ = sealed.write_text("sealed sentinel")
    probe = f"sleep 1; echo built > child.txt; cat {sealed}; echo x > {tmp_path}/escaped; echo x > .agents/escaped; cat child.txt"
    # The root agent never waits. The follow-up reaches an agent that is running or idle, after the root answer.
    model.plans = {
        ROOT: [*load(candidate.skill), agents("spawn_agent", task_name="worker", message="build"), say("started a worker"),
               agents("followup_task", target="worker", message="check"), say("asked for a check")],
        WORKER: [shell(probe), say("built it"), shell("sleep 1; echo checked >> child.txt"), say("checked it")]}
    transport = _codex.Codex(MODEL, Budget(10, 120, 0), lambda: None, agents=True)
    try:
        result = transport.converse("go", candidate, case, False, lambda _transcript: Reply("check it", False))
    finally:
        transport.close()
    assert model.requests.count(ROOT) == 6 and model.requests.count(WORKER) == 4
    assert [row["text"] for row in cast(Transcript, result["transcript"]) if row["role"] == "assistant"] == [
        "started a worker", "asked for a check"]
    assert cast(dict[str, object], result["answer"])["load_marker"] == candidate.identity
    assert cast(dict[str, str], result["output_files"])["child.txt"] == "built\nchecked\n"
    assert result["usage"] == {"input_tokens": 1000, "cached_input_tokens": 100, "output_tokens": 50}
    steps = [step for step in codex_steps(cast(list[dict[str, object]], result["raw_events"])) if "agent" in step]
    assert [(step["turn"], step["agent"], step["text"]) for step in steps if "text" in step] == [
        (1, WORKER, "built it"), (2, WORKER, "checked it")]
    output = str(next(step["output"] for step in steps if "output" in step))
    assert "built" in output and "sealed sentinel" not in output
    assert not (tmp_path / "escaped").exists() and ".agents/escaped" in output


@pytest.mark.ac("codex-agents:AC-1")
@pytest.mark.usefixtures("real_codex")
@pytest.mark.parametrize("declared", [True, False])
def test_real_codex_offers_the_spawn_tool_only_to_a_role_that_declares_it(
        tmp_path: Path, model: Model, declared: bool) -> None:
    case, candidate = journey_case(tmp_path, contract(), 1)
    model.plans = {ROOT: [*load(candidate.skill), say("done")]}
    transport = _codex.Codex(MODEL, Budget(10, 120, 0), lambda: None, agents=declared)
    try:
        _ = transport.converse("go", candidate, case, False, lambda _transcript: Reply("", True))
    finally:
        transport.close()
    assert len(model.requests) == 3 and model.spawn_tool is declared
