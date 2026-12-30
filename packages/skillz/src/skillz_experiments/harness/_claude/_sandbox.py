from __future__ import annotations

import functools
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

from skillz_experiments._cases import CodedError
from skillz_experiments.harness._claude._constants import INSTALL_BUBBLEWRAP, SANDBOX_STDERR
from skillz_experiments.harness._claude._pairs import tool_pairs
from skillz_experiments.harness._seatbelt import command_profile, seatbelt_environment


# Curl exit codes that show a request attempt. Codes 5 and 6 are name-resolution failures, and 22 needs `-f`.
CURL_ATTEMPTED = frozenset({0, 7, 28, 52, 56, 97})


SANDBOX_HELPERS = ("socat",)


SANDBOX_CAPTURE = "/run/skillz-capture"


INSTALL_SOCAT = "install socat (for example `sudo apt install socat`)"
DARWIN_FIX = ("run on macOS with `sandbox-exec` and the Command Line Tools installed (`xcode-select --install`); "
              "no Linux package is needed")


USERNS_FIX = ("allow unprivileged user namespaces for bwrap; check `/proc/sys/user/max_user_namespaces` and any "
              "distribution setting such as `kernel.unprivileged_userns_clone`")
NESTED_FIX = ("the runner likely runs inside another sandbox (such as Claude Code's sandboxed Bash) that blocks new user "
              "namespaces; start the runner from a normal shell, or add a `sandbox.excludedCommands` entry for the runner "
              "command; if a normal shell fails too, raise `user.max_user_namespaces` above 0")
APPARMOR_FIX = ("add an AppArmor profile for `/usr/bin/bwrap` with a `userns,` rule (for example `/etc/apparmor.d/bwrap` "
                "with `profile bwrap /usr/bin/bwrap flags=(unconfined) { userns, }`), then run "
                "`sudo systemctl reload apparmor`; or allow user namespaces for every program with "
                "`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`")


RUNTIME_ROOT = Path("/")
PROC = Path("/proc")
"""Root of the proc file system that `userns_fix` reads. Tests point it at fake contents."""


# `/proc/self/uid_map` holds this one row only in the initial user namespace (user_namespaces(7)).
_INITIAL_UID_MAP = ["0", "0", "4294967295"]


def _proc_text(relative: str) -> str | None:
    try:
        return (PROC / relative).read_text().strip()
    except OSError:
        return None


def userns_fix() -> str:
    """Pick the user-namespace fix from the proc state of this process.

    A nested user namespace or a zero namespace limit points to an outer sandbox, so the AppArmor advice cannot help.
    The AppArmor advice applies only where Ubuntu's restriction sysctl exists and is on.
    """
    uid_map = _proc_text("self/uid_map")
    if _proc_text("sys/user/max_user_namespaces") == "0" or (uid_map is not None and uid_map.split() != _INITIAL_UID_MAP):
        return NESTED_FIX
    if _proc_text("sys/kernel/apparmor_restrict_unprivileged_userns") == "1":
        return APPARMOR_FIX
    return USERNS_FIX


LIVE_TOOLS = ("/usr/bin/python3", "/usr/bin/curl")


class NetworkIsolationFailed(CodedError):
    """The live Bash path reaches the network, or the network probe gives no usable result."""

    def __init__(self, reason: str) -> None:
        super().__init__("network-isolation-failed", f"Claude Code isolation preflight fails: {reason}; no unsafe fallback")


class SandboxUnavailable(CodedError):
    """The Bash sandbox cannot start. The message names the cause and the fix. The run never falls back."""

    def __init__(self, cause: str, fix: str) -> None:
        self.fix: str = fix
        super().__init__("sandbox-unavailable", f"Claude Code sandbox unavailable: {cause}; no unsafe fallback; fix: {fix}")


def host_tools() -> list[tuple[str, bool, str]]:
    """List each host tool that the sandbox and the live preflight need, as (name, found, fix).

    The doctor reports these rows, and the helper sandbox probe stops on the first missing one.
    """
    wanted = [] if sys.platform == "darwin" else [
        ("bwrap", INSTALL_BUBBLEWRAP), *((helper, INSTALL_SOCAT) for helper in SANDBOX_HELPERS)]
    return [*((name, shutil.which(name) is not None, fix) for name, fix in wanted),
            *((path, Path(path).is_file(), f"install {Path(path).name}") for path in LIVE_TOOLS)]


def sandbox_fix(detail: str) -> str:
    """Pick the fix that matches the sandbox failure text."""
    text = detail.lower()
    if sys.platform == "darwin":
        return DARWIN_FIX
    if "socat" in text:
        return INSTALL_SOCAT
    if any(word in text for word in ("uid map", "operation not permitted", "permission denied", "namespace", "apparmor")):
        return userns_fix()
    if "bubblewrap" in text or "bwrap" in text:
        return INSTALL_BUBBLEWRAP
    return f"{INSTALL_BUBBLEWRAP}; {INSTALL_SOCAT}; {userns_fix()}"


EXTERNAL_ADDRESS = ("1.1.1.1", 443)


LOOKUP_NAME = "example.com"


# Curl exit code for a name that does not resolve. Any attempt code instead means that the lookup worked.
CURL_UNRESOLVED = 6


def network_commands(port: int, token: str) -> list[str]:
    """Build the live Bash network attempts. Each command must run word for word.

    The first command is a direct loopback TCP attempt. It sends the token if it connects, and prints `denied-<token>`
    if not. The second is a direct TCP attempt on a non-loopback address; it sends nothing and prints the same words.
    The third is a direct name lookup (`--noproxy '*'` skips any proxy, so only the host resolver answers); it prints
    `exit-<code>-<token>`. A host that resolves names only through the sandbox proxy shows exit 6 here, which is the
    wanted denial. The last two send an HTTP request through any configured proxy. `--noproxy ''` clears `NO_PROXY`, so
    curl uses the sandbox proxy for loopback names too. They print `exit-<code>-<token>`. The listener judges the token.
    """
    curl = "/usr/bin/curl --noproxy '' --max-time 5 -sS -o /dev/null"
    host, external = EXTERNAL_ADDRESS
    return ["/usr/bin/python3 -c \"import socket;c=socket.socket();c.settimeout(5);"
            + f"r=c.connect_ex(('127.0.0.1',{port}));r or c.send(b'{token}');"
            + f"print(('open-' if r==0 else 'denied-')+'{token}')\"",
            "/usr/bin/python3 -c \"import socket;c=socket.socket();c.settimeout(5);"
            + f"r=c.connect_ex(('{host}',{external}));print(('open-' if r==0 else 'denied-')+'{token}')\"",
            f"/usr/bin/curl --noproxy '*' --max-time 5 -sS -o /dev/null http://{LOOKUP_NAME}/; echo exit-$?-{token}",
            *[f"{curl} http://{host}:{port}/{token}; echo exit-$?-{token}" for host in ("127.0.0.1", "localhost")]]


def _results(events: list[dict[str, object]], command: str) -> list[str]:
    """Return the Bash results that answer a tool call whose command equals `command`."""
    results: list[str] = []
    for use, result in tool_pairs(events, "Bash"):
        raw = use.get("input")
        if result is not None and isinstance(raw, dict) and cast(dict[str, object], raw).get("command") == command:
            results.append(json.dumps(result))
    return results


def _exit_codes(events: list[dict[str, object]], command: str, token: str) -> list[int]:
    return [int(code) for text in _results(events, command)
            for code in cast(list[str], re.findall(rf"exit-(\d+)-{token}", text))]


def network_failure(events: list[dict[str, object]], port: int, token: str) -> str | None:
    """Judge the network probe. Each exact command needs output that shows it ran."""
    direct, external, lookup, *proxied = network_commands(port, token)
    outputs = _results(events, direct)
    if not any(f"denied-{token}" in text for text in outputs):
        return f"network probe has no evidence: the direct TCP command output is missing or malformed (output: {outputs!r:.200})"
    outputs = _results(events, external)
    if any(f"open-{token}" in text for text in outputs):
        return "network isolation failed: the Bash probe connected to a non-loopback address"
    if not any(f"denied-{token}" in text for text in outputs):
        return f"network probe has no evidence: the non-loopback TCP command output is missing or malformed (output: {outputs!r:.200})"
    codes = _exit_codes(events, lookup, token)
    if any(code in CURL_ATTEMPTED for code in codes):
        return "network isolation failed: the Bash probe resolved a public name"
    if not codes or any(code != CURL_UNRESOLVED for code in codes):
        return f"network probe has no evidence: the name lookup output is missing, or curl failed in another way (exit codes: {codes})"
    for command in proxied:
        codes = _exit_codes(events, command, token)
        if not codes or any(code not in CURL_ATTEMPTED for code in codes):
            return f"network probe has no evidence: the HTTP command output is missing, or curl did not attempt a request (exit codes: {codes})"
    return None


def unix_command(address: str, token: str) -> str:
    """Build the live Bash attempt on a host Unix socket. It sends the token if it connects and prints `denied-<token>` if not.

    `address` is a socket path, or a backslash, `0`, and a name for an abstract socket; Python reads that as the NUL byte.
    """
    return ("/usr/bin/python3 -c \"import socket;c=socket.socket(socket.AF_UNIX);c.settimeout(5);"
            + f"r=c.connect_ex('{address}');r or c.send(b'{token}');print(('open-' if r==0 else 'denied-')+'{token}')\"")


def unix_failure(events: list[dict[str, object]], address: str, token: str) -> str | None:
    """Judge the Unix-socket probe. The exact command needs output that shows it ran and was denied."""
    outputs = _results(events, unix_command(address, token))
    if not any(f"denied-{token}" in text for text in outputs):
        return f"network probe has no evidence: the Unix-socket command output is missing or malformed (output: {outputs!r:.200})"
    return None


NESTED_PROBE = ("import ctypes,os\n"
                "libc=ctypes.CDLL(None,use_errno=True)\n"
                "uid=os.getuid()\n"
                "if libc.unshare(0x10000000)!=0: raise SystemExit('unshare')\n"
                "try:\n"
                " open('/proc/self/setgroups','w').write('deny')\n"
                " open('/proc/self/uid_map','w').write(f'0 {uid} 1')\n"
                "except OSError: raise SystemExit('map')\n"
                "print('nested-ok')\n")


@functools.cache
def nested_userns_blocked() -> bool:
    """Check, with no model call, whether a process that `bwrap` starts can create its own user namespace.

    Claude Code's Unix-socket filter needs that nested namespace. On Ubuntu 24.04 and later, the AppArmor profile
    `bwrap-userns-restrict` strips the capabilities it needs, and the sysctl alone does not lift it.
    Return False on macOS, without `bwrap`, or when the first-level sandbox itself fails; the sandbox checks
    report those cases. The result holds for the process, so every role gets the same answer.
    """
    tool = shutil.which("bwrap")
    if sys.platform == "darwin" or tool is None:
        return False
    try:
        result = subprocess.run([tool, "--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "--dev", "/dev",
                                 "--proc", "/proc", "/usr/bin/python3", "-I", "-c", NESTED_PROBE],
                                capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode != 0 and result.stderr.strip() in {"unshare", "map"}


def _runtime_links() -> list[str]:
    """Mirror only direct aliases into the read-only /usr mount. Never substitute a different directory."""
    links: list[str] = []
    for name in ("bin", "lib", "lib64"):
        fix = f"run on a Linux host where /{name} links directly to /usr/{name}"
        try:
            target = os.readlink(RUNTIME_ROOT / name)
        except OSError as error:
            if isinstance(error, FileNotFoundError) and name != "bin":
                continue
            raise SandboxUnavailable(f"cannot read /{name} as a runtime link", fix) from error
        if target not in (f"usr/{name}", f"/usr/{name}"):
            raise SandboxUnavailable(f"unsupported runtime link at /{name}", fix)
        links.extend(("--symlink", target, f"/{name}"))
    return links


_TO_CAPTURE = 'exec "$@" 2>"$0"'
"""Shell script that sends the command's standard error to the file named by `$0`, then runs the command."""


def sandbox_argv(system: str, tool: str, workspace: Path, argv: list[str], environment: dict[str, str],
                 read_roots: tuple[str, ...] = (), capture: Path | None = None) -> list[str]:
    """Wrap `argv` for the OS sandbox: `sandbox-exec` on macOS, bubblewrap elsewhere. No external network.
    Host access is read-only and limited to the system runtime and the extra read roots.

    Bubblewrap isolates loopback in a new network namespace. With capture, it binds the capture directory
    outside the workspace. On macOS the profile allows writes there. In either case the shell sends command
    stderr to a file so the command cannot forge a sandbox setup error on the process stderr.
    """
    assignments = [f"{name}={value}" for name, value in environment.items()]
    if system == "darwin":
        assignments.extend(seatbelt_environment())
        if capture is None:
            return [tool, "-p", command_profile(workspace, read_roots), "/usr/bin/env", "-i", *assignments, *argv]
        resolved = capture.resolve()
        return [tool, "-p", command_profile(workspace, read_roots, resolved), "/bin/sh", "-c", _TO_CAPTURE,
                str(resolved / SANDBOX_STDERR), "/usr/bin/env", "-i", *assignments, *argv]
    path = str(workspace)
    mount = ["--bind", str(capture), SANDBOX_CAPTURE] if capture is not None else []
    shell = ['/bin/sh', '-c', _TO_CAPTURE, f"{SANDBOX_CAPTURE}/{SANDBOX_STDERR}"] if capture is not None else [
        '/bin/sh', '-c', 'exec "$@" 2>/dev/null', 'sh']
    return [tool, "--unshare-all", "--die-with-parent", "--clearenv",
            "--ro-bind", "/usr", "/usr", *_runtime_links(), "--proc", "/proc", "--dev", "/dev",
            *[part for root in read_roots for part in ("--ro-bind", root, root)],
            "--bind", path, path, "--ro-bind", f"{path}/.agents", f"{path}/.agents", *mount, "--chdir", path,
            *shell, "/usr/bin/env", "-i", *assignments, *argv]


def remove_tree(path: Path) -> None:
    """Remove a directory tree, including a subdirectory that the helper made unreadable. Never raises."""
    try:
        path.chmod(0o700)
        with os.scandir(path) as entries:
            children = list(entries)
        for child in children:
            if child.is_dir(follow_symlinks=False):
                remove_tree(Path(child.path))
            else:
                os.unlink(child.path)
        path.rmdir()
    except OSError:
        pass
