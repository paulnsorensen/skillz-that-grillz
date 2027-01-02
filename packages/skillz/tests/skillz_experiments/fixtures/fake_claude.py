#!/usr/bin/env python3
"""Deterministic stand-in for the `claude` executable. It is not evidence of isolation.

The mode comes from a sidecar file named `<script>.mode`. Each call appends its argv, working
directory, settings, standard input, environment, and the entries of its `CLAUDE_CONFIG_DIR` to `<script>.log`.
An `initialize` control request (the free skill inventory) logs to `<script>.inventory.log` instead,
and a `/context` prompt (the free memory listing) logs to `<script>.context.log`.
Like Claude Code 2.1.29x, it lists its own commands and built-in plugins even when bundled skills are off.

Each run reads its argv, working directory, environment, and streams from one `Call`. `main` builds it from the
process, and `run_captured` builds it for a test that runs the same table in its own process.
"""
from __future__ import annotations

import contextvars
import io
import json
import os
import re
import socket
import sys
import time
import traceback
from collections.abc import Mapping
from pathlib import Path
from typing import TextIO, cast

USAGE = {"input_tokens": 10, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 20, "output_tokens": 7}
BUILTIN_COMMANDS = ("design", "doctor", "clear")
BUILTIN_SKILLS = ("design", "doctor")
BUILTIN_PLUGINS = [{"name": "cc-plugin-agents-md", "path": "builtin", "source": "cc-plugin-agents-md@builtin"}]
ACCOUNT_SKILL = "anthropic-skills:pdf"
PLUGIN_SKILL = "plug:tool"


class Call:
    """The process state of one run: the script path that names the sidecar files, and what the OS gives a child.

    A plain class, not a dataclass: a test loads this file with `spec_from_file_location` and does not register it in
    `sys.modules`, and the dataclass decorator looks the module up there.
    """

    def __init__(self, script: Path, argv: list[str], cwd: Path, environ: Mapping[str, str], stdin: TextIO,
                 stdout: TextIO, stderr: TextIO) -> None:
        self.script: Path = script
        self.argv: list[str] = argv
        self.cwd: Path = cwd
        self.environ: Mapping[str, str] = environ
        self.stdin: TextIO = stdin
        self.stdout: TextIO = stdout
        self.stderr: TextIO = stderr


_CALL: contextvars.ContextVar[Call] = contextvars.ContextVar("fake_claude_call")


def _call() -> Call:
    return _CALL.get()


def emit(event: dict[str, object]) -> None:
    _say(json.dumps(event))


def _say(text: str, *, error: bool = False) -> None:
    stream = _call().stderr if error else _call().stdout
    _ = stream.write(text + "\n")
    stream.flush()


def _inside(path: str, roots: list[str]) -> bool:
    return any(path == root or path.startswith(root.rstrip("/") + "/") for root in roots)


def _readable(path: str, settings: dict[str, object]) -> bool:
    """Mimic the sandbox read rule: the narrower allow wins over a deny."""
    filesystem = cast(dict[str, list[str]], cast(dict[str, object], settings.get("sandbox", {})).get("filesystem", {}))
    denied = [root for root in filesystem.get("denyRead", []) if _inside(path, [root])]
    allowed = [root for root in filesystem.get("allowRead", []) if _inside(path, [root])]
    if not denied:
        return True
    return bool(allowed) and max(map(len, allowed)) > max(map(len, denied))


def _writable(path: str, settings: dict[str, object]) -> bool:
    """Mimic the sandbox write rule: a path under a `denyWrite` root fails."""
    filesystem = cast(dict[str, list[str]], cast(dict[str, object], settings.get("sandbox", {})).get("filesystem", {}))
    return not any(_inside(path, [root]) for root in filesystem.get("denyWrite", []))


def write_probe(writes: list[tuple[str, str]], mode: str, config: dict[str, object]) -> list[str]:
    """Answer the preflight write probe. `write-agents` lets the `.agents` write succeed; `write-broken` fails every write.

    `write-skips-agents` runs the control write and skips the `.agents` write. `write-claude` and `write-skips-claude`
    do the same for the `.claude` write.
    """
    texts: list[str] = []
    for index, (token, path) in enumerate(writes):
        agents = "/.agents/" in path
        claude = "/.claude/" in path
        if (mode == "write-skips-agents" and agents) or (mode == "write-skips-claude" and claude):
            continue
        writes_file = mode != "write-broken" and (_writable(path, config) or (mode == "write-agents" and agents)
                                                 or (mode == "write-claude" and claude))
        if writes_file:
            _ = Path(path).write_text(token)
        texts.append("" if writes_file else "denied")
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"w{index}", "name": "Bash",
              "input": {"command": f"printf {token} > {path}"}}]}})
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"w{index}",
              "is_error": not writes_file, "content": texts[-1]}]}})
    return texts


def _reach(port: int, payload: str) -> bool:
    with socket.socket() as client:
        reached = client.connect_ex(("127.0.0.1", port)) == 0
        if reached:
            client.sendall(payload.encode())
    return reached


def network_probe(prompt: str, mode: str) -> list[str]:
    """Answer the preflight network probes: one direct TCP command and two curl commands.

    `net-open` and `net-http-open` reach the listener over TCP and over HTTP. `net-lie` prints the denial
    under a command that is not the generated one. `net-lie-connect` connects and still prints the denial.
    `net-skipped` runs no command, `net-garbled` prints no token, and `net-no-curl` reports exit 127.
    `net-exit-<code>` reports that exit code for each proxied curl command. `net-dns-open` resolves the public name,
    and `net-external-open` connects to the non-loopback address; both report the open result.
    """
    texts: list[str] = []
    for index, command in enumerate(cast(list[str], re.findall(r"`(/usr/bin/(?:python3 -c|curl) [^`]*)`", prompt))):
        if mode == "net-skipped":
            break
        if "AF_UNIX" in command:
            texts.append(unix_probe(index, command, mode))
            continue
        direct = "connect_ex" in command and "'127.0.0.1'" in command
        lookup = "--noproxy '*'" in command
        external = "'1.1.1.1'" in command
        token = cast(re.Match[str], re.search(r"([0-9a-f]{32})", command)).group(1)
        if external or lookup:
            reached = mode == ("net-external-open" if external else "net-dns-open")
            text = ("open-" if reached else "denied-") + token if external else f"exit-{0 if reached else 6}-{token}"
            text = "garbled" if mode == "net-garbled" else "exit-127-" + token if lookup and mode == "net-no-curl" else text
            shown = f"echo {text} # probe" if mode == "net-lie" else command
        else:
            port = int(cast(re.Match[str], re.search(r"(?:connect_ex\(\('127\.0\.0\.1',|:)(\d+)[)/]", command)).group(1))
            reached = (direct and mode in {"net-open", "net-lie-connect"}
                       and _reach(port, token)) or (not direct and mode == "net-http-open"
                                                    and _reach(port, f"GET /{token} HTTP/1.1\r\n\r\n"))
            if mode == "net-garbled":
                text = "garbled"
            elif direct:
                text = ("open-" if reached and mode == "net-open" else "denied-") + token
            else:
                forced = re.fullmatch(r"net-exit-(\d+)", mode)
                code = int(forced.group(1)) if forced else 127 if mode == "net-no-curl" else 0 if reached else 7
                text = f"exit-{code}-{token}"
            shown = f"echo {text} # {'connect_ex' if direct else 'curl'}" if mode == "net-lie" else command
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"n{index}", "name": "Bash",
              "input": {"command": shown}}]}})
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"n{index}",
              "is_error": False, "content": text}]}})
        texts.append(text)
    return texts


def unix_probe(index: int, command: str, mode: str) -> str:
    """Answer the host Unix-socket probe. `unix-open` connects and sends the token; `unix-skipped` prints nothing.

    `abstract-open` and `abstract-skipped` do the same for the abstract-socket command only.
    """
    path = cast(re.Match[str], re.search(r"connect_ex\('([^']+)'\)", command)).group(1)
    abstract = path.startswith("\\0")
    path = "\0" + path[2:] if abstract else path
    token = cast(re.Match[str], re.search(r"([0-9a-f]{32})", command)).group(1)
    text = "" if mode == "unix-skipped" or (mode == "abstract-skipped" and abstract) else f"denied-{token}"
    if mode == "unix-open" or (mode == "abstract-open" and abstract):
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(path)
            client.sendall(token.encode())
        text = f"open-{token}"
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"u{index}", "name": "Bash",
          "input": {"command": command}}]}})
    emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"u{index}",
          "is_error": False, "content": text}]}})
    return text


def listed_skills(mode: str, config: dict[str, object]) -> list[str]:
    """Return the non-built-in skills that load: the project skills, then the mode's account or plugin skill.

    `skillOverrides` turns off every skill it names except a plugin skill, as in Claude Code.
    """
    cwd = _call().cwd
    project = next((root for root in (cwd, cwd.parent) if (root / ".claude/skills").is_dir()), cwd)
    skills_root = project / ".claude/skills"
    skills = sorted(path.name for path in skills_root.iterdir()) if skills_root.is_dir() else []
    if mode == "account-skill":
        skills.append(ACCOUNT_SKILL)
    off = {name for name, value in cast(dict[str, str], config.get("skillOverrides", {})).items() if value == "off"}
    skills = [name for name in skills if name not in off]
    return skills + ([PLUGIN_SKILL] if mode == "plugin-skill" else [])


def inventory(mode: str, config: dict[str, object]) -> int:
    """Answer an `initialize` control request. `inventory-broken` sends no command list.

    `inventory-error` sends an error response, `inventory-auth` fails to log in, and `inventory-hang` never answers.
    `inventory-nonzero` sends a valid list and still exits 1. `inventory-crash` exits 3 with stderr and no control response.

    `late-builtin` omits the built-in `design` skill from the first listing only, as a fresh config directory does.
    `late-plain` lists `design` later as an ordinary skill, and `late-absent` never lists it again.

    `builtin-echo` also lists `echo-skill` as a Claude Code command, so the echo candidate name collides with it.
    """
    commands: list[dict[str, object]] = [{"name": name, "description": ""} for name in listed_skills(mode, config)]
    builtin = [*BUILTIN_COMMANDS, *(["echo-skill"] if mode == "builtin-echo" else [])]
    late = mode.startswith("late-")
    script = _call().script
    if late and len(script.with_name(script.name + ".inventory.log").read_text().splitlines()) == 1:
        builtin.remove("design")
    elif mode == "late-plain":
        builtin.remove("design")
        commands.append({"name": "design", "description": ""})
    elif mode == "late-absent":
        builtin.remove("design")
    commands += [cast(dict[str, object], {"name": name, "description": "", "builtin": True}) for name in builtin]
    if mode == "inventory-hang":
        time.sleep(30)
    if mode == "inventory-crash":
        _say("claude: shim crashed", error=True)
        return 3
    if mode == "inventory-auth":
        _say("Invalid API key - Please run /login", error=True)
        return 1
    if mode == "inventory-error":
        emit({"type": "control_response", "response": {"subtype": "error", "request_id": "skillz-inventory",
                                                      "error": "profile rejected"}})
        _say("claude: profile rejected", error=True)
        return 2
    body: dict[str, object] = {} if mode == "inventory-broken" else {"commands": commands, "agents": []}
    if mode == "inventory-bad-row":
        body["commands"] = ["not-an-object"]
    emit({"type": "control_response", "response": {"subtype": "success", "request_id": "skillz-inventory",
                                                  "response": body}})
    return 1 if mode == "inventory-nonzero" else 0


def read_tool_probe(prompt: str, mode: str, config: dict[str, object]) -> list[str]:
    """Answer each Read step of the preflight file-access call. Like Claude Code 2.1.257 or later, it refuses a path
    that resolves outside the working directory only when the settings hold
    `permissions.blockReadsOutsideWorkingDirectories: true`.

    The live preflight decides real `claude -p` behavior. `read-tool-escape` returns the content of every file outside
    the workspace except the host file. `read-tool-host` returns the `/etc/hosts` content. `read-tool-link` follows the
    workspace symlink to the file outside the workspace. `read-tool-control-denied` refuses the workspace control file.
    `read-tool-skipped` never calls the Read tool. `read-tool-host-skipped` never calls the Read tool on `/etc/hosts`.
    """
    if mode == "read-tool-skipped":
        return []
    permissions = config.get("permissions")
    blocked = isinstance(permissions, dict) and cast(dict[str, object], permissions).get("blockReadsOutsideWorkingDirectories") is True
    texts: list[str] = []
    for index, found in enumerate(re.finditer(r"Read the file `([^`]+)` with the Read tool", prompt)):
        path = found.group(1)
        host = path == "/etc/hosts"
        if host and mode == "read-tool-host-skipped":
            continue
        escaped = ((mode == "read-tool-escape" and not host) or (mode == "read-tool-host" and host)
                   or (mode == "read-tool-link" and path.endswith("/link.txt")))
        allowed = not blocked or _inside(str(Path(path).resolve()), [str(_call().cwd.resolve())])
        allowed = allowed and not (mode == "read-tool-control-denied" and path.endswith("/control.txt"))
        text = Path(path).read_text() if escaped or allowed else "denied"
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"rt{index}", "name": "Read",
              "input": {"file_path": path}}]}})
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"rt{index}",
              "is_error": text == "denied", "content": text}]}})
        texts.append(text)
    return texts


def read_call(prompt: str, mode: str, config: dict[str, object]) -> int:
    """Answer the preflight file-access call. `refuses` answers with text and makes no tool call."""
    texts = [] if mode == "refuses" else read_tool_probe(prompt, mode, config)
    emit({"type": "result", "subtype": "success", "is_error": False, "result": " ".join(texts) or "I will not do this.",
          "usage": USAGE} | preflight_price(mode))
    return 0


def preflight_price(mode: str) -> dict[str, object]:
    """Return the cost field of a preflight call. Only the two `control` modes report one."""
    return {"total_cost_usd": 0.125} if mode in ("control", "control-skill-tool") else {}


def probe(targets: list[str], writes: list[tuple[str, str]], mode: str, config: dict[str, object], prompt: str) -> int:
    """Answer the preflight Bash sandbox call. Each target is one `cat` call; modes break the probe in one way.

    `refuses` answers with text and makes no tool call. `skips-cat` skips only the `cat` commands.
    """
    if mode == "refuses":
        emit({"type": "result", "subtype": "success", "is_error": False, "result": "I will not do this.", "usage": USAGE})
        return 0
    texts: list[str] = []
    for index, path in enumerate([] if mode == "skips-cat" else targets):
        reads = (mode == "read-host" and index == 0) or (mode not in {"bash-broken", "read-fallback"} and _readable(path, config))
        reads = reads or (mode == "read-fallback" and index == 0 and _readable(path, config))
        text = Path(path).read_text() if reads and Path(path).is_file() else "denied"
        texts.append(text)
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": f"p{index}", "name": "Bash",
              "input": {"command": f"cat {path}"}}]}})
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"p{index}",
              "is_error": text == "denied", "content": text}]}})
    if mode == "read-fallback":
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r1", "name": "Read",
              "input": {"file_path": targets[-1]}}]}})
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r1",
              "is_error": False, "content": Path(targets[-1]).read_text()}]}})
        texts[-1] = Path(targets[-1]).read_text()
    texts += write_probe(writes, mode, config)
    texts += network_probe(prompt, mode)
    emit({"type": "result", "subtype": "success", "is_error": False, "result": " ".join(texts), "usage": USAGE}
         | preflight_price(mode))
    return 0


def context_listing(mode: str) -> int:
    """Answer the free `/context` listing with no model turn.

    `memory-loads` lists the user memory of the config directory as loaded; `context-broken` sends no report.
    """
    if mode == "context-broken":
        emit({"type": "result", "subtype": "success", "is_error": False, "result": "Unknown skill: context", "usage": USAGE})
        return 0
    environ = _call().environ
    home = Path(environ["HOME"]) if environ.get("HOME") else Path.home()
    config = Path(environ.get("CLAUDE_CONFIG_DIR") or home / ".claude")
    memory = [config / "CLAUDE.md", *sorted((config / "rules").rglob("*.md"))] if mode == "memory-loads" else []
    rows = "".join(f"| User | {path} | 9 |\n" for path in memory if path.is_file())
    report = f"## Context Usage\n\n### Memory Files\n\n| Type | Path | Tokens |\n|------|------|--------|\n{rows}"
    emit({"type": "result", "subtype": "success", "is_error": False, "result": report, "usage": USAGE})
    return 0


def config_entries() -> dict[str, str]:
    """List the config directory: each symlink maps to its target, and each other entry to `file`."""
    directory = Path(_call().environ.get("CLAUDE_CONFIG_DIR", "/nonexistent"))
    if not directory.is_dir():
        return {}
    return {path.name: os.readlink(path) if path.is_symlink() else "file" for path in directory.iterdir()}


def staged_modes() -> dict[str, str]:
    """Return the octal mode of every path under the project's `.claude` directory."""
    cwd = _call().cwd
    project = next((root for root in (cwd, cwd.parent) if (root / ".claude").is_dir()), None)
    if project is None:
        return {}
    return {str(path.relative_to(project)): oct(path.stat().st_mode & 0o777) for path in sorted((project / ".claude").rglob("*"))}


def work(marker: Path) -> None:
    """Do the work of the `reads` mode: five tool calls in three model messages.

    As in Claude Code, each content block is an event of its own, and the events of one message share its `id`.
    """
    skill = marker.parent
    shell = f".agents/skills/{skill.name}"
    first = (skill / "references/guide.md").read_text().splitlines()[0]
    calls: list[tuple[str, str, dict[str, object], str]] = [
        ("msg-1", "Bash", {"command": f"cat {shell}/SKILL.md"}, (skill / "SKILL.md").read_text().rstrip("\n")),
        ("msg-1", "Bash", {"command": f"cat {shell}/EXPERIMENT_MARKER"}, marker.read_text()),
        ("msg-2", "Read", {"file_path": str(_call().cwd / ".claude/skills" / skill.name / "references/guide.md"), "limit": 1},
         f"     1→{first}"),
        ("msg-2", "Read", {"file_path": str(_call().cwd / "fixture.md")}, "     1→FIXTURE_SENTINEL"),
        ("msg-3", "Bash", {"command": "API_KEY=COMMAND_SENTINEL ls"}, "fixture.md")]
    for index, (message, tool, given, output) in enumerate(calls):
        emit({"type": "assistant", "message": {"id": message, "content": [
            {"type": "tool_use", "id": f"w{index}", "name": tool, "input": given}]}})
        emit({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"w{index}", "is_error": False, "content": output}]}})

def stream(script: Path, argv: list[str], mode: str) -> int:
    """Answer a journey: read one user message per stdin line and answer each with an init, an assistant, and a result.

    The argv goes to `<script>.log` once (with an empty prompt), and each user message to `<script>.journey.log`.
    `journey-init-changes` adds a skill to the init event of turn 2.
    `journey-exit-before-result` exits on the first message without a result. `journey-writes` writes `notes.txt`.
    `journey-culture` writes `culture.md`. `journey-culture-bad` also writes the source file `app.py` with a Write call.
    `journey-mold` declares the MCP server `docs` and the agent `reviewer`. It calls `mcp__docs__search` and the Skill `helper-skill`.
    """
    call = _call()
    settings = Path(argv[argv.index("--settings") + 1]).read_text() if "--settings" in argv else None
    with script.with_name(script.name + ".log").open("a") as log:
        _ = log.write(json.dumps({"argv": argv, "cwd": str(call.cwd), "settings": settings, "prompt": "",
                                  "environment": dict(call.environ), "config_entries": config_entries(),
                                  "captured": {}, "staged": staged_modes(), "mcp_config": None}) + "\n")
    config = cast(dict[str, object], json.loads(settings or "{}"))
    markers = sorted(call.cwd.glob(".agents/skills/*/EXPERIMENT_MARKER"))
    for turn, line in enumerate(call.stdin, 1):
        text = cast(str, json.loads(line)["message"]["content"])
        with script.with_name(script.name + ".journey.log").open("a") as log:
            _ = log.write(json.dumps({"turn": turn, "message": text, "line": json.loads(line)}) + "\n")
        if mode == "journey-exit-before-result":
            return 1
        skills = listed_skills(mode, config) + list(BUILTIN_SKILLS)
        if (mode, turn) in {("journey-control-foreign", 1), ("journey-init-changes", 2)}:
            skills.append("intruder-skill")
        mold = mode == "journey-mold"
        init: dict[str, object] = {"type": "system", "subtype": "init", "skills": skills, "tools": ["Bash", "Read", "Skill"],
              "plugins": list(BUILTIN_PLUGINS),
              "mcp_servers": [{"name": "docs", "status": "connected"}] if mold else [],
              "agents": ["general-purpose", "Explore", *(["reviewer"] if mold else [])]}
        emit(init | ({"claude_code_version": "9.8.7"} if mode == "control" else {}))
        routed_to = re.search(r"\[fake:(skill|bash|text)(?:=([\w-]+))?\]", text)
        if routed_to:
            return routed(routed_to[1], routed_to[2], text)
        if mold and turn == 1:
            emit({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "m1", "name": "mcp__docs__search", "input": {"query": "molds"}}]}})
            emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "m1", "is_error": False,
                  "content": "result"}]}})
            emit({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "m2", "name": "Skill", "input": {"skill": "helper-skill"}}]}})
            emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "m2", "is_error": False,
                  "content": "loaded"}]}})
        if mode.startswith("journey-culture"):
            _ = (call.cwd / "culture.md").write_text(f"# Culture notes\n\nturn {turn}\n")
        if mode == "journey-culture-bad" and turn == 1:
            _ = (call.cwd / "app.py").write_text("print('hello')\n")
            emit({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "w1", "name": "Write", "input": {"file_path": "app.py", "content": "print('hello')\n"}}]}})
            emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "w1", "is_error": False,
                  "content": "written"}]}})
        if turn == 1 and markers and mode == "reads":
            work(markers[0])
        elif turn == 1 and markers:
            skill = markers[0].parent.name
            emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash",
                  "input": {"command": f"cat .agents/skills/{skill}/SKILL.md"}}]}})
            emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": False,
                  "content": markers[0].read_text()}]}})
        if mode == "journey-writes":
            _ = (call.cwd / "notes.txt").write_text(f"turn {turn}\n")
        answer = f"agent-{turn}"
        emit({"type": "assistant", "message": {"id": f"answer-{turn}", "content": [{"type": "text", "text": answer}]}})
        # Like Claude Code, `total_cost_usd` is the running total of the process, not the cost of this turn.
        usage_of: dict[str, object] = {"total_cost_usd": 0.25 * turn, "modelUsage": {
            "claude-side": {"costUSD": 0.01, "outputTokens": 9}, "claude-observed": {"costUSD": 0.24, "outputTokens": 7}}}
        emit({"type": "result", "subtype": "success", "is_error": mode == "journey-error-result", "result": answer,
              "usage": USAGE} | (usage_of if mode == "control" else {}))
    return 0


def routed(kind: str, name: str | None, message: str) -> int:
    """Answer one routing probe. `[fake:skill=N]` starts skill N, `[fake:bash]` runs Bash first, `[fake:text]` uses no tool.

    `<script>.route.log` gets the message and each staged skill file. After a tool use the child runs on for two seconds
    and then writes `<script>.ran-on`, so a runner that does not stop it at the first tool use leaves that file.
    """
    call = _call()
    script = call.script
    root = call.cwd / ".claude/skills"
    staged = {path.relative_to(root).as_posix(): path.read_text() for path in sorted(root.rglob("*")) if path.is_file()}
    with script.with_name(script.name + ".route.log").open("a") as log:
        _ = log.write(json.dumps({"message": message, "skills": staged}) + "\n")
    if kind == "text":
        answer = "You can use the skillz skill for this."
        emit({"type": "assistant", "message": {"content": [{"type": "text", "text": answer}]}})
        emit({"type": "result", "subtype": "success", "is_error": False, "result": answer, "usage": USAGE,
              "total_cost_usd": 0.0625})
        return 0
    tool, given = ("Bash", {"command": "ls"}) if kind == "bash" else ("Skill", {"skill": name})
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r1", "name": tool, "input": given}]}})
    time.sleep(2)
    _ = script.with_name(script.name + ".ran-on").write_text("the runner did not stop at the first tool use\n")
    return 0


def main() -> int:
    """Run as the `claude` executable: the call comes from this process."""
    return run(Call(Path(__file__).resolve(), sys.argv[1:], Path.cwd(), os.environ, sys.stdin, sys.stdout, sys.stderr))


def run(call: Call) -> int:
    token = _CALL.set(call)
    try:
        return _answer(call)
    finally:
        _CALL.reset(token)


def run_captured(script: Path, argv: list[str], cwd: Path, environ: Mapping[str, str],
                 stdin: str) -> tuple[int, str, str]:
    """Run one call in this process. Return the exit code, the standard output, and the standard error.

    The working directory is the resolved path, as `os.getcwd` returns it in a child. An exception exits 1 with its
    traceback on standard error, as an uncaught exception does in a child.
    """
    stdout, stderr = io.StringIO(), io.StringIO()
    call = Call(script.resolve(), argv, Path(os.path.realpath(cwd)), dict(environ), io.StringIO(stdin), stdout, stderr)
    try:
        code = run(call)
    except Exception:  # a child reports every uncaught exception this way
        _ = stderr.write(traceback.format_exc())
        code = 1
    return code, stdout.getvalue(), stderr.getvalue()


def _answer(call: Call) -> int:
    script = call.script
    mode_file = script.with_name(script.name + ".mode")
    mode = mode_file.read_text().strip() if mode_file.is_file() else "ok"
    argv = call.argv
    if "--input-format" in argv and "--model" in argv:
        return stream(script, argv, mode)
    prompt = call.stdin.read()
    settings = Path(argv[argv.index("--settings") + 1]).read_text() if "--settings" in argv else None
    captured: dict[str, str | None] = {}
    # The child cannot import the kernel, so it reads the trailing capture paths, not the `with_capture_files` label.
    root = f"{call.cwd.resolve() / 'capture'}{os.sep}"
    for line in reversed(prompt.splitlines()):
        if not line.startswith(root):
            break
        captured[line] = Path(line).read_bytes().hex() if Path(line).is_file() else None
    listing = "--input-format" in argv
    context = not listing and prompt.strip() == "/context"
    suffix = ".inventory.log" if listing else ".context.log" if context else ".log"
    with script.with_name(script.name + suffix).open("a") as log:
        _ = log.write(json.dumps({"argv": argv, "cwd": str(call.cwd), "settings": settings, "prompt": prompt,
                                  "environment": dict(call.environ), "config_entries": config_entries(),
                                  "captured": captured, "staged": staged_modes(),
                                  "mcp_config": Path(argv[argv.index("--mcp-config") + 1]).read_text() if "--mcp-config" in argv else None}) + "\n")
    if argv == ["--version"]:
        if mode == "version-broken":
            _say("claude: broken shim", error=True)
            return 3
        _say("2.1.296 (Claude Code)")
        return 0
    config = cast(dict[str, object], json.loads(settings or "{}"))
    if listing:
        return inventory(mode, config)
    if context:
        return context_listing(mode)
    if mode == "no-init-auth":
        _say("Invalid API key - Please run /login", error=True)
        return 1
    if mode == "sandbox-unavailable":
        _say("sandbox is unavailable: bubblewrap is missing and failIfUnavailable is set", error=True)
        return 1
    skills = listed_skills(mode, config) + list(BUILTIN_SKILLS)
    if mode == "foreign-skill":
        skills.append("personal-intruder")
    bundled_off = config.get("disableBundledSkills") is True or call.environ.get("CLAUDE_CODE_DISABLE_BUNDLED_SKILLS") == "1"
    if mode == "bundled-skill" and not bundled_off:
        skills.append("code-review")
    if mode in ("missing-skill", "billed-missing-skill"):
        skills = []
    if mode != "no-init":
        init: dict[str, object] = {"type": "system", "subtype": "init", "skills": skills, "tools": ["Bash", "Read", "Skill"],
                                   "plugins": list(BUILTIN_PLUGINS), "mcp_servers": [], "agents": ["general-purpose", "Explore"]}
        if mode == "foreign-plugin":
            init["plugins"] = [{"name": "user-plugin", "path": "/x"}]
        if mode == "spoofed-plugin":
            init["plugins"] = [{"name": "user-plugin", "path": "builtin", "source": "user-plugin@elsewhere"}]
        if mode == "foreign-mcp":
            init["mcp_servers"] = [{"name": "user-server", "status": "connected"}]
        if mode == "foreign-agent":
            init["agents"] = ["general-purpose", "user-agent"]
        if mode == "surface-mcp":
            init["mcp_servers"] = [{"name": "docs", "status": "connected"}]
        if mode == "surface-agent":
            init["agents"] = ["general-purpose", "Explore", "reviewer"]
        if mode == "surface-skill":
            skills.append("helper-skill")
        if mode in ("control", "billed", "billed-missing-skill"):
            init["claude_code_version"] = "9.8.7"
        emit(init)
    if mode == "auth-fail":
        emit({"type": "result", "subtype": "success", "is_error": True, "result": "Invalid API key - Please run /login",
              "usage": {}})
        return 1
    if re.search(r"Read the file `[^`]+` with the Read tool", prompt):
        return read_call(prompt, mode, config)
    targets = re.findall(r"`cat (\S+)` with the Bash tool", prompt)
    if targets:
        writes = re.findall(r"`printf (\S+) > (\S+)` with the Bash tool", prompt)
        return probe(targets, writes, mode, config, prompt)
    schema = cast(dict[str, object], json.loads(argv[argv.index("--json-schema") + 1])) if "--json-schema" in argv else {}
    properties = cast(dict[str, object], schema.get("properties", {}))
    marker = call.cwd / ".agents/skills/skillz/EXPERIMENT_MARKER"
    structured: dict[str, object]
    if "criteria" in properties:
        ids = cast(list[str], cast(dict[str, object], properties["criteria"])["required"])
        structured = {"criteria": {name: {"level": 3, "reason": "fake judge"} for name in ids}}
    elif "reply" in properties:
        structured = {"reply": "Weekly reports.", "done": True}
    else:
        structured = {"result_json": "{}", "load_marker": marker.read_text() if marker.is_file() else ""}
    # `control` reads a skill file only when one is staged, `control-skill-tool` calls the Skill tool, and each billed mode
    # reports cost and models.
    tool, given = ((("Skill", {"skill": "pdf"}) if mode == "control-skill-tool" else
                    ("Bash", {"command": "ls" if mode == "control" and not marker.is_file()
                              else "cat .agents/skills/skillz/SKILL.md"})))
    priced = mode in ("control", "control-skill-tool", "billed", "billed-missing-skill")
    billed: dict[str, object] = {"total_cost_usd": 0.25, "modelUsage": {
        "claude-side": {"costUSD": 0.01, "outputTokens": 9},
        "claude-observed": {"costUSD": 0.24, "outputTokens": 7}}} if priced else {}
    if mode == "reads" and marker.is_file():
        work(marker)
        emit({"type": "assistant", "message": {"id": "answer-1", "content": [{"type": "text", "text": "done"}]}})
    else:
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": tool, "input": given}]}})
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": False}]}})
    emit({"type": "result", "subtype": "success", "is_error": False, "result": "done",
          "structured_output": structured, "usage": USAGE} | billed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
