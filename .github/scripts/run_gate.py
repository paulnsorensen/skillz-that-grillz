"""Run the repository quality checks with bounded parallel jobs."""
from __future__ import annotations

import contextlib
import fcntl
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Generator
from pathlib import Path
from typing import BinaryIO, TextIO

Job = tuple[str, list[str]]
ROOT = Path(__file__).resolve().parents[2]
# Each running step: its name, its output file, its start time, and its deadline in seconds (0 for none).
_ACTIVE: dict[subprocess.Popen[bytes], tuple[str, BinaryIO, float, int]] = {}
# The steps that the gate killed at their deadline.
_EXPIRED: set[subprocess.Popen[bytes]] = set()
_cancelled = False
PACKAGE_MODES = frozenset({"fromargs", "agent-session-analytics"})
LIVE_FLAG = "SKILLZ_LIVE"
SKIP_VARIABLE = "GATE_SKIP"
# In `skillz` mode when GATE_SHARD is set, run one group of each skillz lane, then one group of wedge tests.
SHARD_VARIABLE = "GATE_SHARD"
# The committed per-test durations that pytest-split balances the shards by (quality-ratchets ADR-004).
DURATIONS_FILE = ROOT / "packages/skillz/.test_durations"
# CI runs these lanes in their own job (`just test-skillz`) and skips them in the gate job.
SKILLZ_LANES = ("skillz-e2e-pytest", "skillz-pytest")
# `0` keeps fsync in the pytest lanes; otherwise they run under `eatmydata` when it is on PATH.
EATMYDATA_VARIABLE = "GATE_EATMYDATA"
# The count of gates on one host that run their lanes at the same time; `0` removes the limit.
HOST_SLOTS_VARIABLE = "GATE_HOST_SLOTS"
DEFAULT_HOST_SLOTS = 2
# The pytest lanes write their coverage data here; CI sets it so the jobs can upload the data to the coverage job.
COVERAGE_DIR_VARIABLE = "GATE_COVERAGE_DIR"
# The serial lane that combines the lane data and runs check_coverage.py after every other lane passes.
COVERAGE_LANE = "coverage"
# The report-only step that prints the per-file test times of the committed durations (quality-ratchets ADR-006).
TIME_REPORT = "test-time-report"
# The pytest-timeout limit of one test, in seconds: a hung test fails with a timeout error, so no lane hangs.
UNIT_TIMEOUT = 120
E2E_TIMEOUT = 600
# The hard stop of one step, in seconds; `0` removes it. A test that pytest-timeout fails can still block in cleanup
# that waits with no deadline (a `with Popen` exit or a thread join), so the gate kills the step's process group.
STEP_SECONDS_VARIABLE = "GATE_STEP_SECONDS"
DEFAULT_STEP_SECONDS = 3600
# The skillz unit lane holds most of the skillz test time (packages/skillz/.test_durations), so it ends last.
# Without `TEST_WORKERS`, it gets half of the host CPUs and never fewer than the base count;
# a 4-vCPU CI runner keeps the base count.
SKILLZ_UNIT_LANE = "skillz-pytest"
_OFFLOAD_DIR = "offload-wheels"


def timeout_args(seconds: int) -> list[str]:
    """Return the pytest-timeout options; the `signal` method fails only the hung test and keeps the worker."""
    return ["--timeout", str(seconds), "--timeout-method", "signal"]


def _step_seconds() -> int:
    value = os.environ.get(STEP_SECONDS_VARIABLE, str(DEFAULT_STEP_SECONDS))
    if not value.isdigit():
        raise ValueError(f"{STEP_SECONDS_VARIABLE} must be a non-negative integer: {value!r}")
    return int(value)


@contextlib.contextmanager
def _owned_temp_root() -> Generator[Path]:
    with tempfile.TemporaryDirectory(prefix="sg-", dir="/var/tmp") as directory:
        previous_tmpdir = os.environ.get("TMPDIR")
        os.environ["TMPDIR"] = directory
        try:
            yield Path(directory)
        finally:
            if previous_tmpdir is None:
                _ = os.environ.pop("TMPDIR", None)
            else:
                os.environ["TMPDIR"] = previous_tmpdir


def _environment() -> dict[str, str]:
    """Return the step environment without `SKILLZ_LIVE`, so no gate step makes a real model call."""
    return {name: value for name, value in os.environ.items() if name != LIVE_FLAG}


def parse_shard(value: str) -> tuple[int, int]:
    """Return `(index, count)` from `<index>/<count>`, with `1 <= index <= count`."""
    index, separator, count = value.partition("/")
    if separator and index.isdigit() and count.isdigit() and 1 <= int(index) <= int(count):
        return int(index), int(count)
    raise ValueError(f"{SHARD_VARIABLE} must be <index>/<count> with 1 <= index <= count: {value!r}")


def split_arguments(index: int, count: int, durations: Path | None = None) -> list[str]:
    """Run group `index` of `count`. Only the skillz lanes read and store durations.

    pytest-split reads the split data from the file that it then writes. `--clean-durations` makes it write
    only the tests of this run, so the stored file holds this shard's durations alone.
    """
    group = ["--splits", str(count), "--group", str(index), "--splitting-algorithm", "least_duration"]
    if durations is None:
        return group
    return group + ["--durations-path", str(durations), "--store-durations", "--clean-durations"]


def _sharded(jobs: list[Job], shard: tuple[int, int], directory: Path) -> list[Job]:
    """Run one group of each skillz lane and store its durations to `<directory>/<lane>.<i>of<n>.json`.

    Each lane starts from a copy of the committed durations file, so the split reads the committed data.
    Each lane also writes a JUnit report to `<lane>.<i>of<n>.xml`: its `tests` count is the count of tests that
    the shard selected, which the time ratchet compares with the merged durations (quality-ratchets ADR-006).
    Remove the files of an earlier run first: a retry that skips a lane must not leave that lane's stale copy,
    because the merge rejects a test id that two files hold.
    """
    index, count = shard
    directory.mkdir(parents=True, exist_ok=True)
    for stale in [*directory.glob("*.json"), *directory.glob("*.xml")]:
        stale.unlink()
    sharded: list[Job] = []
    for name, command in jobs:
        durations = directory / f"{name}.{index}of{count}.json"
        _ = shutil.copyfile(DURATIONS_FILE, durations)
        junit = ["--junitxml", str(directory / f"{name}.{index}of{count}.xml")]
        sharded.append((name, command + junit + split_arguments(index, count, durations)))
    return sharded


def fsync_wrapper() -> list[str]:
    """Return the `eatmydata` prefix for the pytest lanes, or `[]` if it is off or missing.

    The pytest lanes write only below the gate temporary root, so a lost flush loses nothing.
    The wrapper makes fsync a no-op and so stops the flush storm of the run records.
    Tests that replace `os.fsync` still see their replacement.
    """
    if os.environ.get(EATMYDATA_VARIABLE) == "0":
        return []
    path = shutil.which("eatmydata")
    return [path] if path else []


def _host_slots() -> int:
    value = os.environ.get(HOST_SLOTS_VARIABLE, str(DEFAULT_HOST_SLOTS))
    if not value.isdigit():
        raise ValueError(f"{HOST_SLOTS_VARIABLE} must be a non-negative integer: {value!r}")
    return int(value)


def _lock_dir() -> Path:
    """Return the per-user directory of the host slot files."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    base = Path(runtime) if runtime else Path.home() / ".cache"
    return base / "skillz-gate"


def try_slot(slots: int) -> TextIO | None:
    """Lock one free slot file and return it open, or return `None` if every slot is busy.

    The kernel releases a `flock` when the last descriptor closes, so a killed gate frees its slot.
    """
    directory = _lock_dir()
    directory.mkdir(parents=True, exist_ok=True)
    for index in range(slots):
        handle = (directory / f"slot-{index}.lock").open("a")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            continue
        return handle
    return None


@contextlib.contextmanager
def host_slot(slots: int) -> Generator[None]:
    """Hold one of `slots` host-wide gate slots; wait while all of them are busy."""
    if slots == 0:
        yield
        return
    handle = try_slot(slots)
    if handle is None:
        print(f"… waiting for a host gate slot ({slots} busy; {HOST_SLOTS_VARIABLE} sets the count)", flush=True)
        while handle is None:
            _check_cancelled()
            time.sleep(0.2)
            handle = try_slot(slots)
        print("✓ host gate slot", flush=True)
    try:
        yield
    finally:
        handle.close()


def _check_cancelled() -> None:
    if _cancelled:
        raise KeyboardInterrupt


def _start(name: str, command: list[str]) -> bool:
    _check_cancelled()
    print(f"→ {name}" + (" (eatmydata)" if Path(command[0]).name == "eatmydata" else ""), flush=True)
    output = tempfile.TemporaryFile()
    try:
        process = subprocess.Popen(
            command, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT,
            start_new_session=True, env=_environment(),
        )
    except OSError as error:
        output.close()
        print(f"✗ {name}\n{error}", flush=True)
        return False
    _ACTIVE[process] = (name, output, time.monotonic(), _step_seconds())
    _check_cancelled()
    return True


def _expire_overdue() -> None:
    """Kill the process group of each step past its deadline; `_finish` then reports the step as failed."""
    now = time.monotonic()
    for process, (_name, _output, started, seconds) in _ACTIVE.items():
        if seconds and now - started >= seconds and process not in _EXPIRED and process.poll() is None:
            _EXPIRED.add(process)
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def _finish(process: subprocess.Popen[bytes]) -> bool:
    name, output, _started, seconds = _ACTIVE.pop(process)
    status = process.wait()
    expired = process in _EXPIRED
    _EXPIRED.discard(process)
    if status or expired:
        _ = output.seek(0)
        print(f"✗ {name}\n{output.read().decode(errors='replace')}", end="", flush=True)
        if expired:
            print(f"\n✗ {name}: killed at the {seconds} s step deadline ({STEP_SECONDS_VARIABLE})", flush=True)
    else:
        print(f"✓ {name}", flush=True)
    output.close()
    return status == 0 and not expired


def run_step(name: str, command: list[str]) -> bool:
    if not _start(name, command):
        return False
    process = next(iter(_ACTIVE))
    while process.poll() is None:
        _check_cancelled()
        _expire_overdue()
        time.sleep(0.02)
    _check_cancelled()
    return _finish(process)


def _pin_compiler_root() -> bool:
    """Keep compiler storage independent of the private homes that tests assign."""
    os.environ["UV_PYTHON_INSTALL_BIN"] = "0"
    root = os.environ.get("UV_PYTHON_INSTALL_DIR")
    if not root:
        _ = os.environ.pop("UV_PYTHON_INSTALL_DIR", None)
        if not _start("python-root", ["uv", "python", "dir"]):
            return False
        process = next(iter(_ACTIVE))
        while process.poll() is None:
            _check_cancelled()
            time.sleep(0.02)
        _check_cancelled()
        output = _ACTIVE[process][1]
        _ = output.seek(0)
        root = output.read().decode(errors="replace").strip()
        if not _finish(process):
            return False
        if not root:
            print("uv python dir returned an empty compiler root", file=sys.stderr)
            return False
        if len(root.splitlines()) != 1 or not Path(root).is_absolute():
            print("uv python dir must return one absolute compiler root", file=sys.stderr)
            return False
    os.environ["UV_PYTHON_INSTALL_DIR"] = str((ROOT / root).resolve())
    return True


def run_jobs(jobs: list[Job], workers: int) -> bool:
    pending = iter(jobs)
    passed = True
    while True:
        _check_cancelled()
        while len(_ACTIVE) < workers:
            _check_cancelled()
            try:
                name, command = next(pending)
            except StopIteration:
                break
            if not _start(name, command):
                passed = False
        if not _ACTIVE:
            return passed
        _expire_overdue()
        finished = [process for process in _ACTIVE if process.poll() is not None]
        if not finished:
            time.sleep(0.02)
            continue
        for process in finished:
            if not _finish(process):
                passed = False


def _stop_children() -> None:
    children = tuple(_ACTIVE)
    for process in children:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    for process in children:
        try:
            _ = process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        _ = process.wait(timeout=2)
        _EXPIRED.discard(process)
        output = _ACTIVE.pop(process)[1]
        output.close()


def coverage_dir(temp_root: Path) -> Path:
    """Create and return the lane coverage data directory: `$GATE_COVERAGE_DIR`, else one below the temporary root.

    Remove the lane data of an earlier run, so the coverage lane never combines stale data.
    """
    configured = os.environ.get(COVERAGE_DIR_VARIABLE)
    directory = Path(configured).resolve() if configured else temp_root / "cov"
    directory.mkdir(parents=True, exist_ok=True)
    for stale in [*directory.glob("*.cov"), *directory.glob("*.cov.*")]:
        stale.unlink()
    return directory


def _covered(lane: str, data_dir: Path) -> tuple[list[str], list[str]]:
    """Return the prefix that names one lane's coverage data file, and the `coverage run` command that wraps pytest.

    Every lane measures every workspace package, because the tests of one package also run another's code.
    `--parallel-mode` and `patch = ["subprocess"]` make the controller, each xdist worker, and each test subprocess
    write their own `<data file>.<host>.<pid>.<random>`. Only the coverage lane combines them.
    A CI shard tags its file name with the shard, so the coverage job can merge every shard's files.
    The sources are absolute, so a test subprocess with another working directory measures the same tree.
    """
    shard = os.environ.get(SHARD_VARIABLE, "").replace("/", "of")
    data_file = data_dir / f"{lane}{'.' + shard if shard else ''}.cov"
    sources = ",".join(str(source) for source in sorted((ROOT / "packages").glob("*/src")))
    return ["env", f"COVERAGE_FILE={data_file}"], ["coverage", "run", "--parallel-mode", f"--source={sources}",
                                                   "-m", "pytest"]


def unit_workers(base: int, explicit: bool, cpus: int | None) -> int:
    """Return the worker count of the skillz unit lane: `base` if `TEST_WORKERS` is set, else at least half the CPUs."""
    return base if explicit else max(base, (cpus or 1) // 2)


def _test_jobs(test_workers: int, cache_root: Path, data_dir: Path | None = None, unit: int | None = None) -> list[Job]:
    root = ["uv", "run", "--locked", "--no-sync", "--all-groups"]
    wedge = ["uv", "run", "--locked", "--no-sync", "--project", "packages/wedge"]
    skillz = ["uv", "run", "--locked", "--no-sync", "--project", "packages/skillz"]
    fromargs = ["uv", "run", "--locked", "--no-sync", "--project", "packages/fromargs"]
    analytics = ["uv", "run", "--locked", "--no-sync", "--project", "packages/agent-session-analytics"]
    # Only the `--no-sync` pytest lanes run without fsync; they write only below `cache_root` and the coverage directory.
    eat = fsync_wrapper()
    data_dir = data_dir or cache_root / "cov"

    def pytest(lane: str, runner: list[str], paths: list[str], key: str, timeout: int = UNIT_TIMEOUT) -> Job:
        prefix, measured = _covered(lane, data_dir)
        if lane == SKILLZ_UNIT_LANE:
            prefix.append(f"SKILLZ_TEST_OFFLOAD_WHEELS={cache_root / _OFFLOAD_DIR}")
        workers = unit if unit and lane == SKILLZ_UNIT_LANE else test_workers
        return lane, eat + prefix + runner + [*measured, *paths, "-q", "-n", str(workers), "--dist", "worksteal",
                                              *timeout_args(timeout), "--basetemp", str(cache_root / key),
                                              "-o", f"cache_dir={cache_root / (key + 'c')}"]

    # The slow process-level e2e suite runs as its own job, in parallel with the skillz unit tests.
    skillz_e2e = "packages/skillz/tests/skillz_experiments/e2e"
    return [
        pytest("skillz-e2e-pytest", skillz, [skillz_e2e], "e", E2E_TIMEOUT),
        pytest("wedge-pytest", wedge, ["packages/wedge/tests"], "l"),
        pytest("skillz-pytest", skillz, ["packages/skillz/tests", "--ignore", skillz_e2e], "s"),
        pytest("fromargs-pytest", fromargs, ["packages/fromargs/tests"], "f"),
        ("skill-validator-tests", root + ["python", ".github/scripts/test_validate_skills.py"]),
        ("eval-validator-tests", root + ["python", ".github/scripts/test_validate_evals.py"]),
        ("skill-validator", root + ["python", ".github/scripts/validate_skills.py"]),
        ("eval-validator", root + ["python", ".github/scripts/validate_evals.py"]),
        ("reference-tests", root + ["python", ".github/scripts/test_check_skillz_references.py"]),
        ("reference-check", root + ["python", ".github/scripts/check_skillz_references.py"]),
        ("architecture-tests", root + ["python", ".github/scripts/test_check_architecture.py"]),
        ("architecture-check", root + ["python", ".github/scripts/check_architecture.py"]),
        ("slice-guard-tests", root + ["python", ".github/scripts/test_check_slices.py"]),
        ("slice-guard", root + ["python", ".github/scripts/check_slices.py", "check", "--strict"]),
        ("depth-ratchet-tests", root + ["python", ".github/scripts/test_check_depth.py"]),
        ("depth-ratchet", root + ["python", ".github/scripts/check_depth.py", "check"]),
        ("ac-trace-tests", root + ["python", ".github/scripts/test_check_ac_trace.py"]),
        ("ac-trace", root + ["python", ".github/scripts/check_ac_trace.py"]),
        ("dead-code-tests", root + ["python", ".github/scripts/test_check_dead_code.py"]),
        ("file-size-tests", root + ["python", ".github/scripts/test_check_file_lengths.py"]),
        ("file-size", root + ["python", ".github/scripts/check_file_lengths.py", "check"]),
        ("test-size-tests", root + ["python", ".github/scripts/test_check_test_counts.py"]),
        ("test-size", root + ["python", ".github/scripts/check_test_counts.py", "check"]),
        ("coverage-tests", root + ["python", ".github/scripts/test_check_coverage.py"]),
        ("gate-runner-tests", root + ["python", ".github/scripts/test_run_gate.py"]),
        ("pr-title-workflow-tests", root + ["python", ".github/scripts/test_pr_title_workflow.py"]),
        ("close-linked-issues-tests", root + ["python", ".github/scripts/test_close_linked_issues.py"]),
        ("dependabot-automerge-tests", root + ["python", ".github/scripts/test_dependabot_automerge.py"]),
        ("dist-publisher-tests", root + ["python", ".github/scripts/test_publish_dist.py"]),
        ("durations-merge-tests", root + ["python", ".github/scripts/test_merge_durations.py"]),
        ("durations-check-tests", root + ["python", ".github/scripts/test_check_test_durations.py"]),
        ("durations-refresh-tests", root + ["python", ".github/scripts/test_refresh_durations.py"]),
        pytest("agent-session-analytics-pytest", analytics, ["packages/agent-session-analytics/tests"], "a"),
        ("fromargs-typecheck", fromargs + ["basedpyright", "--project", "packages/fromargs"]),
        ("wedge-check", wedge + ["wedge", "check", "--root", "packages/wedge/examples/skills",
                              "--root", "packages/wedge/examples/consumer/skills"]),
    ]


def _check_jobs() -> list[Job]:
    root = ["uv", "run", "--locked", "--no-sync", "--all-groups"]
    return [
        ("yaml", ["just", "lint-yaml"]),
        ("typecheck", root + ["basedpyright"]),
        ("scripts-typecheck", root + ["basedpyright", "--project", ".github/scripts"]),
        ("py-dead-code", root + ["python", ".github/scripts/check_dead_code.py"]),
    ]


def _skipped() -> frozenset[str]:
    """Return the lane names in `GATE_SKIP`; reject a name that is not a lane."""
    names = frozenset(part.strip() for part in os.environ.get(SKIP_VARIABLE, "").split(",") if part.strip())
    lanes = {name for name, _ in _test_jobs(1, Path("/tmp")) + _check_jobs()} | {COVERAGE_LANE}
    unknown = sorted(names - lanes)
    if unknown:
        raise ValueError(f"{SKIP_VARIABLE} names unknown lanes: {', '.join(unknown)}")
    return names


def _coverage(data_dir: Path, skip: frozenset[str]) -> int:
    """Run the coverage lane after every other lane passes; it needs the data of every pytest lane."""
    missing = sorted(name for name in skip if name.endswith("-pytest"))
    if COVERAGE_LANE in skip or missing:
        reason = f"needs {', '.join(missing)}" if missing and COVERAGE_LANE not in skip else f"skipped by {SKIP_VARIABLE}"
        print(f"- {COVERAGE_LANE} ({reason})", flush=True)
        return 0
    command = ["uv", "run", "--locked", "--no-sync", "--all-groups", "python", ".github/scripts/check_coverage.py",
               str(data_dir)]
    return 0 if run_step(COVERAGE_LANE, command) else 1


def _time_report() -> None:
    """Print the per-file test-time report of the committed durations; it never fails the gate (ADR-006).

    The local host often runs other gates and agents, so only the CI coverage job enforces the time ceilings.
    """
    command = ["uv", "run", "--locked", "--no-sync", "--all-groups", "python",
               ".github/scripts/check_test_durations.py", "report", str(DURATIONS_FILE)]
    _check_cancelled()
    print(f"→ {TIME_REPORT}", flush=True)
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, env=_environment(), check=False)
    except OSError as error:
        print(f"- {TIME_REPORT} (not run: {error})", flush=True)
        return
    print(f"• {TIME_REPORT} (report only)\n{result.stdout}{result.stderr}", end="", flush=True)


def _without(jobs: list[Job], skip: frozenset[str]) -> list[Job]:
    for name, _ in jobs:
        if name in skip:
            print(f"- {name} (skipped by {SKIP_VARIABLE})", flush=True)
    return [job for job in jobs if job[0] not in skip]


def _prepare(formatters: list[Job] | None = None) -> bool:
    """Run the format steps beside the workspace sync, then build the skill archives.

    The format steps write only root Markdown and tracked YAML, and the sync reads no file that they write
    (the root project is not a package), so the steps overlap.
    Main tracks no archive (ADR-012), and the skillz tests run the built archives, so the build runs before any reader.
    """
    steps = [*(formatters or []), ("workspace-env", ["uv", "sync", "--locked", "--all-packages", "--all-groups",
                                                      "--all-extras"])]
    if not run_jobs(steps, len(steps)):
        return False
    return run_step("wedge-bundle", ["uv", "run", "--locked", "--no-sync", "--project", "packages/wedge",
                                     "wedge", "bundle", "skills/skillz"])


def _run_test_jobs(jobs: list[Job], workers: int, temp_root: Path, slots: int, wedge: list[str] | None = None) -> bool:
    if any(name == SKILLZ_UNIT_LANE for name, _ in jobs):
        command = [
            "uv", "run", "--locked", "--no-sync", "--project", "packages/skillz", "python",
            "packages/skillz/tests/skillz_experiments/offload_wheels.py",
            "packages/skillz/src/skillz_experiments/run/offload-uv.lock",
            str(temp_root / _OFFLOAD_DIR),
        ]
        if not run_step("stage-offload-wheels", command):
            return False
    with host_slot(slots):
        passed = run_jobs(jobs, workers)
        # Keep wedge off the CPUs while the skillz lanes record test times.
        if wedge is not None:
            passed = run_step("wedge-pytest", wedge) and passed
        return passed


def run_gate(mode: str, workers: int, test_workers: int, temp_root: Path, skip: frozenset[str], slots: int,
             unit: int | None = None) -> int:
    formatters: list[Job] = (
        [("markdown", ["just", "lint-md-fix"]), ("yaml-fmt", ["just", "lint-yaml-fmt-fix"])]
        if mode == "fix" else
        [("markdown", ["just", "lint-md"]), ("yaml-fmt", ["just", "lint-yaml-fmt"])]
    )
    if not _prepare(formatters):
        return 1
    data_dir = coverage_dir(temp_root)
    jobs = _without(_test_jobs(test_workers, temp_root, data_dir, unit) + _check_jobs(), skip)
    passed = _run_test_jobs(jobs, workers, temp_root, slots)
    _time_report()
    return _coverage(data_dir, skip) if passed else 1


def _workers(name: str) -> int:
    value = os.environ.get(name, "4")
    try:
        number = int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be a positive integer: {value!r}") from error
    if number < 1:
        raise ValueError(f"{name} must be a positive integer: {value!r}")
    return number


def _interrupted(_signum: int, _frame: object) -> None:
    global _cancelled
    _cancelled = True


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in {"fix", "check", "test", "skillz", *PACKAGE_MODES} or (
        args[0] not in PACKAGE_MODES and len(args) != 1
    ) or len(args) > 2:
        print("usage: run_gate.py fix|check|test|skillz|fromargs|agent-session-analytics [python]", file=sys.stderr)
        return 2
    try:
        workers, test_workers = _workers("GATE_JOBS"), _workers("TEST_WORKERS")
        unit = unit_workers(test_workers, "TEST_WORKERS" in os.environ, os.cpu_count())
        slots = _host_slots()
        _ = _step_seconds()
        skip = _skipped()
        value = os.environ.get(SHARD_VARIABLE, "")
        if value and args[0] != "skillz":
            raise ValueError(f"{SHARD_VARIABLE} applies only to `run_gate.py skillz`")
        shard = parse_shard(value) if value else None
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    global _cancelled
    _cancelled = False
    previous_term = signal.signal(signal.SIGTERM, _interrupted)
    previous_int = signal.signal(signal.SIGINT, _interrupted)
    try:
        with _owned_temp_root() as temp_root:
            try:
                if not _pin_compiler_root():
                    return 1
                if args[0] in PACKAGE_MODES:
                    package = args[0]
                    command = ["uv", "run", "--locked"]
                    if len(args) == 2 and args[1]:
                        command += ["--python", args[1]]
                    command += ["--project", f"packages/{package}", "pytest", f"packages/{package}/tests",
                                "-q", "-n", str(test_workers), "--dist", "worksteal", *timeout_args(UNIT_TIMEOUT),
                                "--basetemp", str(temp_root / "f"),
                                "-o", f"cache_dir={temp_root / 'fc'}"]
                    # `uv run --locked` can sync the environment, so this lane keeps fsync.
                    with host_slot(slots):
                        return 0 if run_step(f"{package}-pytest", command) else 1
                if args[0] in {"test", "skillz"}:
                    # These modes write the lane data but do not check it: CI's coverage job combines the shards.
                    data_dir = coverage_dir(temp_root)
                    all_jobs = _test_jobs(test_workers, temp_root, data_dir, unit)
                    jobs = [job for job in all_jobs if job[0] in SKILLZ_LANES] if args[0] == "skillz" else all_jobs
                    jobs = _without(jobs, skip)
                    if shard:
                        # The shard durations sit below the coverage directory, apart from the lane data.
                        jobs = _sharded(jobs, shard, data_dir / "durations")
                    if not _prepare():
                        return 1
                    wedge = None
                    if shard and "wedge-pytest" not in skip:
                        wedge = dict(all_jobs)["wedge-pytest"] + split_arguments(*shard)
                    return 0 if _run_test_jobs(jobs, workers, temp_root, slots, wedge) else 1
                return run_gate(args[0], workers, test_workers, temp_root, skip, slots, unit)
            except KeyboardInterrupt:
                _stop_children()
                print("interrupted", file=sys.stderr)
                return 130
    finally:
        _ = signal.signal(signal.SIGTERM, previous_term)
        _ = signal.signal(signal.SIGINT, previous_int)


if __name__ == "__main__":
    sys.exit(main())
