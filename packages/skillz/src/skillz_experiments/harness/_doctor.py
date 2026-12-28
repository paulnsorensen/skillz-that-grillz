"""Free host checks for a run: every check that needs no model call, in one pass, before the first question."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import cast

from skillz_experiments.harness._executable import MissingInstall
from skillz_experiments.harness._harness import Configuration
from skillz_experiments.harness._roles import BUILTIN_ADAPTERS, adapter_class, require_harness


def doctor(harness: str | None, executable: str | None = None) -> dict[str, object]:
    """Run every free host check for `harness` and report all of them. It makes no model call.

    `ok` is False when any check fails. Checks that need a model call report `needs-live`.
    The `credential` row names the credential kind of the harness: a subscription login, an API key,
    an unverified macOS Keychain login, or missing. `executable` names the CLI selected for a configured role.
    """
    selected = require_harness(harness, BUILTIN_ADAPTERS)
    checks = adapter_class(selected).host_checks(executable)
    return {"ok": not any(check.status == "fail" for check in checks), "harness": selected,
            "checks": [check.data() for check in checks], "live_calls": 0}


def host_report(selections: Sequence[tuple[str, str | None]], *, target: Path | None = None) -> dict[str, object]:
    """Run the host checks of each `(harness, executable)` pair. One pair gives its own report.

    Several pairs give one report with a flat `checks` list. Each check name carries the harness as a prefix,
    and the executable too when two pairs share a harness.
    """
    reports: list[dict[str, object]] = []
    for harness, executable in selections:
        if target is not None and executable is None:
            try:
                executable = Configuration.host_cli(harness, target)
            except MissingInstall as error:
                reports.append(error.report)
                continue
        reports.append(doctor(harness, executable))
    if len(reports) == 1:
        return reports[0]
    harnesses = [harness for harness, _ in selections]
    checks: list[dict[str, object]] = []
    for (harness, executable), report in zip(selections, reports):
        label = harness if harnesses.count(harness) == 1 else f"{harness}({executable})"
        checks += [row | {"check": f"{label}:{row['check']}"} for row in cast(list[dict[str, object]], report["checks"])]
    return {"ok": all(report["ok"] for report in reports), "harness": "+".join(dict.fromkeys(harnesses)),
            "checks": checks, "live_calls": 0}
