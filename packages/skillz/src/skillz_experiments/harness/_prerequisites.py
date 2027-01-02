"""Check the tools a run needs, inside the task transport's sandbox, before paid preflight."""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

from skillz_experiments._candidate import make_workspace
from skillz_experiments._cases import CodedError
from skillz_experiments._contract import Grader
from skillz_experiments._graders import OUTPUT_DIRECTORY, Sandbox
from skillz_experiments._records import script_argument
from skillz_experiments._runtime import SandboxTimeout
from skillz_experiments.harness._claude import ClaudeCode
from skillz_experiments.harness._transport import Transport

# A grading command needs real output. Check its launcher and any named external Python
# script without running the grader on a made-up answer. Fixture paths are case-local.
_ACCESS = """import os, shutil, sys
if not shutil.which(sys.argv[1]):
    sys.exit(1)
if len(sys.argv) > 2 and not (os.path.isfile(sys.argv[2]) and os.access(sys.argv[2], os.R_OK)):
    sys.exit(2)
"""


def _access(argv: tuple[str, ...]) -> list[str]:
    script = script_argument(Path(argv[0]), argv[1:], sandboxed=False)
    return ["/usr/bin/python3", "-I", "-c", _ACCESS, argv[0],
            *([str(script)] if script is not None and script.is_absolute() else [])]


def _probe(task: object, role: str, argv: list[str]) -> str | None:
    if not isinstance(task, Sandbox):
        return "no sandbox operation"
    with TemporaryDirectory(prefix="skillz-prerequisite-") as directory:
        workspace = make_workspace(Path(directory) / "workspace")
        if role != "task":
            (workspace / OUTPUT_DIRECTORY).mkdir()
        try:
            status, _, _ = task.sandbox(workspace, argv)
        except SandboxTimeout:
            return "timed out"
        except CodedError:
            raise  # Preserve isolation and budget stops.
        except (OSError, RuntimeError, ValueError):
            return "could not start"
        return None if status == 0 else f"exit {status}"


def prerequisites(task: Transport, graders: Mapping[str, Grader], evidence: dict[str, object]) -> dict[str, object]:
    """Verify isolation first. Both command and capture graders use the task sandbox, not the judge."""
    if not graders:
        return {}
    if isinstance(task, ClaudeCode):
        task.check_helper_sandbox()  # The full Claude preflight also makes paid calls.
    else:
        evidence["task"] = task.preflight()
    passed: dict[str, dict[str, str]] = {}
    for kind, grader in graders.items():
        for name, argv in grader.commands().items():
            role = name.removesuffix("_probe")
            command = list(argv) if name.endswith("_probe") else _access(argv)
            if cause := _probe(task, role, command):
                raise CodedError("prerequisite-unavailable",
                                 f"{kind} {role} prerequisite: {cause} in the task sandbox; check the required tools",
                                 {"category": "environment-unavailable", "kind": kind, "check": role, "cause": cause})
            passed.setdefault(kind, {})[role] = "passed"
    return {"prerequisites": passed}
